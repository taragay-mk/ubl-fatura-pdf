"""CLI giriş noktası."""

from __future__ import annotations

import argparse
import logging
import multiprocessing
import os
import time
from pathlib import Path

from rich.console import Console
from rich.progress import track

from ubl_fatura_pdf import __version__
from ubl_fatura_pdf.config import load_portfoy
from ubl_fatura_pdf.date_audit import DateAuditRow, print_date_audit_tables
from ubl_fatura_pdf.report import (
    print_summary_panel,
    write_error_csv,
    write_summary_csv,
    write_summary_xlsx,
)
from ubl_fatura_pdf.worker import discover_sources, fatura_worker


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ubl-fatura-pdf",
        description=(
            "UBL-TR e-Fatura/e-Arşiv XML ve ZIP dosyalarından çevrimdışı PDF ve özet CSV üretir."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--vkn",
        default=os.getenv("UBL_FATURA_VKN"),
        help="Mükellef VKN/TCKN (GELEN/GIDEN yön tespiti için). Verilmezse etkileşimli sorulur.",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path.cwd(),
        help="ZIP ve XML dosyalarının aranacağı klasör (varsayılan: mevcut klasör).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Çıktıların yazılacağı klasör (varsayılan: input-dir).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=max(1, (os.cpu_count() or 2) - 1),
        help="Paralel işçi sayısı (varsayılan: CPU çekirdek sayısı - 1).",
    )
    parser.add_argument(
        "--portfoy",
        type=Path,
        default=None,
        help="Opsiyonel yerel portfoy.json dosya yolu.",
    )
    parser.add_argument(
        "--no-pause",
        action="store_true",
        help="İşlem sonunda 'Enter' beklemesini kapatır.",
    )
    parser.add_argument(
        "--utc",
        action="store_true",
        help="SigningTime kontrolünü Europe/Istanbul (UTC+3) yerine UTC olarak gösterir.",
    )
    return parser


def _select_vkn_interactive(portfoy_path: Path | None) -> str | None:
    portfoy = load_portfoy(portfoy_path)
    if portfoy:
        print("\nMÜKELLEF SEÇİMİ\n" + "=" * 45)
        for key, (vkn, unvan) in portfoy.items():
            print(f"[{key}] {unvan} ({vkn})")
        print("[M] Manuel VKN/TCKN girişi\n" + "=" * 45)
        secim = input("Seçiminiz: ").strip()
        if secim in portfoy:
            return portfoy[secim][0]
        if secim.upper() == "M":
            return input("VKN/TCKN girin: ").strip() or None
        return None
    return input("Mükellef VKN/TCKN girin: ").strip() or None


def _setup_logging(output_dir: Path, run_id: str) -> Path:
    log_path = output_dir / f"islem_log_{run_id}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        handlers=[
            logging.FileHandler(log_path, mode="w", encoding="utf-8"),
            logging.StreamHandler(),
        ],
        force=True,
    )
    return log_path


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    args = _build_parser().parse_args(argv)

    interactive = args.vkn is None
    aktif_vkn = args.vkn or _select_vkn_interactive(args.portfoy)
    if not aktif_vkn:
        print("VKN/TCKN belirtilmedi, çıkılıyor.")
        return 1

    input_dir = args.input_dir.resolve()
    output_dir = (args.output_dir or input_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    run_id = f"{time.strftime('%Y%m%d_%H%M%S')}_{os.getpid()}"
    _setup_logging(output_dir, run_id)

    sources = discover_sources(input_dir)
    if not sources:
        print(f"İşlenecek XML veya ZIP bulunamadı: {input_dir}")
        return 0

    num_workers = max(1, min(args.workers, len(sources)))
    chunk_size = (len(sources) + num_workers - 1) // num_workers
    chunks = [sources[i : i + chunk_size] for i in range(0, len(sources), chunk_size)]

    print(f"{len(sources)} XML bulundu. {num_workers} çekirdek ile paralel render başlatıldı...")
    start_time_global = time.time()
    raw_results: list[tuple[list[str], float]] = []
    tum_hatalar: list[tuple[str, str, str]] = []
    date_audit_rows: list[DateAuditRow] = []

    if num_workers == 1:
        res_list, err_list, date_list = fatura_worker(
            chunks[0], output_dir, aktif_vkn, use_utc=args.utc
        )
        raw_results.extend(res_list)
        tum_hatalar.extend(err_list)
        date_audit_rows.extend(date_list)
    else:
        with multiprocessing.Pool(processes=num_workers) as pool:
            async_results = [
                pool.apply_async(fatura_worker, (chunk, output_dir, aktif_vkn, args.utc))
                for chunk in chunks
            ]
            for res in track(async_results, description="İşleniyor"):
                res_list, err_list, date_list = res.get()
                raw_results.extend(res_list)
                tum_hatalar.extend(err_list)
                date_audit_rows.extend(date_list)

    hata_path: Path | None = None
    if tum_hatalar:
        hata_path = output_dir / f"Hata_Listesi_{run_id}.csv"
        write_error_csv(hata_path, tum_hatalar)

    if raw_results:
        raw_results.sort(key=lambda item: (item[0][2], item[0][0], item[0][1]))
        rows = [item[0] for item in raw_results]
        durations = [item[1] for item in raw_results]

        rapor_path = output_dir / f"Fatura_Ozet_Raporu_{run_id}.csv"
        xlsx_path = output_dir / f"Fatura_Ozet_Raporu_{run_id}.xlsx"
        date_audit_rows.sort(
            key=lambda r: (
                0 if r.yon == "Giden" else 1,
                -(r.fark_gun if r.fark_gun is not None else -9999),
                r.fatura_no,
            )
        )
        write_summary_csv(rapor_path, rows)
        write_summary_xlsx(xlsx_path, rows, date_audit_rows)
        print_summary_panel(
            rows=rows,
            durations=durations,
            errors=tum_hatalar,
            bulunan_xml=len(sources),
            elapsed_sec=time.time() - start_time_global,
            rapor_path=rapor_path,
            hata_path=hata_path,
        )
        print(f"Excel Raporu             : {xlsx_path.name}")
        print_date_audit_tables(Console(), date_audit_rows, use_utc=args.utc)
    elif hata_path is not None:
        print(
            f"\nUYARI: {len(sources)} XML bulundu ama hiçbiri işlenemedi! "
            f"Detaylar: {hata_path.name}"
        )

    if interactive and not args.no_pause:
        input("\nBitti. Kapatmak için Enter...")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
