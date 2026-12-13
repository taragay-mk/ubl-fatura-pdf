"""ZIP / düz XML keşfi ve paralel PDF üretim işçisi."""

from __future__ import annotations

import io
import os
import shutil
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lxml import etree
from playwright.sync_api import sync_playwright
from saxonche import PySaxonProcessor

from ubl_fatura_pdf.date_audit import DateAuditRow, evaluate_invoice_date_audit
from ubl_fatura_pdf.parser import find_valid_xslt, parse_invoice_xml
from ubl_fatura_pdf.xslt_engine import kisa_hata, xslt_html_uret

PAGE_RESTART_LIMIT = 40


@dataclass(frozen=True, slots=True)
class SourceItem:
    """İşlenecek tek bir XML kaynağını temsil eder (düz XML, ZIP içi XML veya iç-içe ZIP)."""

    path: Path
    member_name: str | None = None
    inner_member: str | None = None

    @property
    def display_name(self) -> str:
        if self.inner_member:
            return f"{self.path.name}::{self.inner_member}"
        if self.member_name:
            return f"{self.path.name}::{self.member_name}"
        return self.path.name

    def read_bytes(self) -> bytes:
        if self.member_name is None:
            return self.path.read_bytes()
        with zipfile.ZipFile(self.path, "r") as zf:
            if self.inner_member is None:
                return zf.read(self.member_name)
            with zipfile.ZipFile(io.BytesIO(zf.read(self.member_name)), "r") as inner_zf:
                return inner_zf.read(self.inner_member)


def _is_ignored_entry(name: str) -> bool:
    norm = name.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    return "__MACOSX" in parts or (bool(parts) and parts[-1].startswith("._"))


def discover_sources(input_dir: Path) -> list[SourceItem]:
    """Klasördeki düz .xml dosyalarını, .zip ve iç-içe .zip içindeki .xml dosyalarını toplar."""
    items: list[SourceItem] = []

    for xml_path in sorted(input_dir.glob("*.xml")):
        if xml_path.is_file() and not _is_ignored_entry(xml_path.name):
            items.append(SourceItem(path=xml_path))

    for zp in sorted(input_dir.glob("*.zip")):
        try:
            with zipfile.ZipFile(zp, "r") as zf:
                for name in zf.namelist():
                    if _is_ignored_entry(name):
                        continue
                    lower = name.lower()
                    if lower.endswith(".xml"):
                        items.append(SourceItem(path=zp, member_name=name))
                    elif lower.endswith(".zip"):
                        with zipfile.ZipFile(io.BytesIO(zf.read(name)), "r") as sz:
                            for inner_name in sz.namelist():
                                if _is_ignored_entry(inner_name):
                                    continue
                                if inner_name.lower().endswith(".xml"):
                                    items.append(
                                        SourceItem(
                                            path=zp,
                                            member_name=name,
                                            inner_member=inner_name,
                                        )
                                    )
        except Exception:
            continue

    return items


def _process_single_invoice(
    xml_bytes: bytes,
    page: Any,
    output_dir: Path,
    aktif_vkn: str,
    saxon_proc: Any,
    xslt_proc: Any,
    xslt_cache: dict[tuple[str, str], Any],
    use_utc: bool = False,
) -> tuple[list[str] | None, str | None, DateAuditRow | None]:
    """Tek XML faturasını işler: XML+PDF yazar, CSV satırı, hata ve 7 gün denetim satırı döner."""
    try:
        root, ns, invoice = parse_invoice_xml(xml_bytes, aktif_vkn)
        hedef = output_dir / invoice.belge_tipi / invoice.yon / invoice.yil / invoice.ay
        hedef.mkdir(parents=True, exist_ok=True)
        base = invoice.base_filename

        (hedef / f"{base}.xml").write_bytes(
            etree.tostring(root, encoding="utf-8", xml_declaration=True)
        )

        pdf_durum = "XSLT_YOK"
        pdf_hata: str | None = None
        xslt_bytes = find_valid_xslt(root, ns)
        if xslt_bytes is not None:
            try:
                html_str = xslt_html_uret(root, xslt_bytes, saxon_proc, xslt_proc, xslt_cache)
                page.emulate_media(media="print")
                page.set_content(html_str, wait_until="networkidle", timeout=60000)
                page.pdf(path=str(hedef / f"{base}.pdf"), format="A4", print_background=True)
                pdf_durum = "OK"
            except Exception as exc:
                pdf_durum = "HATA"
                pdf_hata = kisa_hata(exc, 500)

        date_row: DateAuditRow | None = None
        if invoice.root_tag == "Invoice":
            date_row = evaluate_invoice_date_audit(
                yon=invoice.yon,
                fatura_no=invoice.fatura_no,
                issue_date=invoice.tarih,
                issue_time=invoice.issue_time,
                signing_time=invoice.signing_time,
                use_utc=use_utc,
            )

        return invoice.to_csv_row(pdf_durum), pdf_hata, date_row
    except Exception as exc:
        return None, kisa_hata(exc, 250), None


def faturayi_isle_tekil(
    xml_bytes: bytes,
    page: Any,
    output_dir: Path,
    aktif_vkn: str,
    saxon_proc: Any,
    xslt_proc: Any,
    xslt_cache: dict[tuple[str, str], Any],
) -> tuple[list[str] | None, str | None]:
    """Tek bir XML faturasını işler: klasöre XML+PDF yazar, CSV satırı ve varsa hata döner."""
    row, pdf_hata, _ = _process_single_invoice(
        xml_bytes,
        page,
        output_dir,
        aktif_vkn,
        saxon_proc,
        xslt_proc,
        xslt_cache,
    )
    return row, pdf_hata


def _find_system_chromium() -> str | None:
    for candidate in ("chromium", "chromium-browser", "google-chrome", "chrome"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


def _launch_chromium(playwright: Any) -> Any:
    """Env veya Playwright Chromium'u başlatır; yoksa sistem Chromium'a düşer."""
    for env_key in ("UBL_FATURA_CHROMIUM", "PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH"):
        env_val = os.environ.get(env_key, "").strip()
        if env_val and Path(env_val).is_file():
            return playwright.chromium.launch(executable_path=env_val, headless=True)

    try:
        return playwright.chromium.launch(headless=True)
    except Exception:
        sys_browser = _find_system_chromium()
        if sys_browser:
            return playwright.chromium.launch(executable_path=sys_browser, headless=True)
        raise


def fatura_worker(
    batch_list: list[SourceItem],
    output_dir: Path,
    aktif_vkn: str,
    use_utc: bool = False,
) -> tuple[list[tuple[list[str], float]], list[tuple[str, str, str]], list[DateAuditRow]]:
    """Bir iş parçacığı/süreç için fatura grubunu Playwright + Saxon ile işler."""
    results: list[tuple[list[str], float]] = []
    hata_kayitlari: list[tuple[str, str, str]] = []
    date_audit_rows: list[DateAuditRow] = []
    processed_count = 0
    xslt_cache: dict[tuple[str, str], Any] = {}

    with sync_playwright() as p, PySaxonProcessor(license=False) as saxon_proc:
        xslt_proc = saxon_proc.new_xslt30_processor()
        browser = _launch_chromium(p)
        context = browser.new_context()
        page = context.new_page()

        for item in batch_list:
            start_t = time.time()
            try:
                xml_bytes = item.read_bytes()
                row, hata_mesaji, date_row = _process_single_invoice(
                    xml_bytes,
                    page,
                    output_dir,
                    aktif_vkn,
                    saxon_proc,
                    xslt_proc,
                    xslt_cache,
                    use_utc=use_utc,
                )
                if row is not None:
                    results.append((row, time.time() - start_t))
                    processed_count += 1
                    if date_row is not None:
                        date_audit_rows.append(date_row)
                    if hata_mesaji:
                        hata_kayitlari.append((item.display_name, "PDF", hata_mesaji))
                else:
                    hata_kayitlari.append((item.display_name, "XML", hata_mesaji or "Bilinmeyen"))

                if processed_count > 0 and processed_count % PAGE_RESTART_LIMIT == 0:
                    page.close()
                    page = context.new_page()
            except Exception as exc:
                hata_kayitlari.append((item.display_name, "GENEL", f"{type(exc).__name__}: {exc}"))
                continue

        browser.close()

    return results, hata_kayitlari, date_audit_rows
