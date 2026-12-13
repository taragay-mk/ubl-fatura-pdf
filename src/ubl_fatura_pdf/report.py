"""Özet CSV, Hata CSV ve konsol istatistik raporu üretimi."""

from __future__ import annotations

import contextlib
import csv
import statistics
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ubl_fatura_pdf.date_audit import DateAuditRow, write_date_audit_sheet

CSV_HEADERS = [
    "Tarih",
    "Fatura No",
    "Yön",
    "VKN/TCKN",
    "Unvan",
    "Vergi Dairesi",
    "Mal/Hizmet",
    "KDV",
    "Tevkifat",
    "Toplam",
    "Ödenecek",
    "PB",
    "Kur",
    "Durum",
    "Belge Tipi",
    "PDF Durumu",
]


def formatla_tr(deger: float) -> str:
    return f"{deger:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def write_summary_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(CSV_HEADERS)
        for row in rows:
            c_row = row.copy()
            c_row[1], c_row[3] = f"'{c_row[1]}", f"'{c_row[3]}"
            writer.writerow(c_row)


def write_summary_xlsx(
    path: Path,
    rows: list[list[str]],
    date_audit_rows: list[DateAuditRow],
) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Fatura Özeti"
    ws.append(CSV_HEADERS)

    hdr_fill = PatternFill("solid", fgColor="1F4E78")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    reg_font = Font(name="Calibri", size=10)
    thin = Side(border_style="thin", color="BFBFBF")
    sep_bottom = Side(border_style="thick", color="1F4E78")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    border_transition = Border(left=thin, right=thin, top=thin, bottom=sep_bottom)
    money_cols = {6, 7, 8, 9, 10}
    rate_col = 12

    for row in rows:
        excel_row: list[str | float] = list(row)
        for idx in (*money_cols, rate_col):
            with contextlib.suppress(ValueError):
                excel_row[idx] = float(str(excel_row[idx]).replace(",", "."))
        ws.append(excel_row)

    for r_idx, xl_row in enumerate(ws.iter_rows(), start=1):
        row_pos = r_idx - 2
        is_yon_transition = (
            0 <= row_pos < len(rows) - 1 and rows[row_pos][2] != rows[row_pos + 1][2]
        )
        row_border = border_transition if is_yon_transition else border
        for c_idx, cell in enumerate(xl_row, start=1):
            cell.border = row_border
            if r_idx == 1:
                cell.fill = hdr_fill
                cell.font = hdr_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
                continue
            cell.font = reg_font
            col_zero = c_idx - 1
            if col_zero in money_cols and isinstance(cell.value, float):
                cell.number_format = "#,##0.00"
                cell.alignment = Alignment(horizontal="right")
            elif col_zero == rate_col and isinstance(cell.value, float):
                cell.number_format = "#,##0.0000"
                cell.alignment = Alignment(horizontal="right")

    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 12), 48)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:P{max(1, ws.max_row)}"

    write_date_audit_sheet(wb, date_audit_rows)
    wb.save(path)


def write_error_csv(path: Path, errors: list[tuple[str, str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f, delimiter=";")
        writer.writerow(["Kaynak Dosya", "Aşama", "Hata Mesajı"])
        for kaynak, asama, mesaj in errors:
            writer.writerow([kaynak, asama, mesaj])


def print_summary_panel(
    rows: list[list[str]],
    durations: list[float],
    errors: list[tuple[str, str, str]],
    bulunan_xml: int,
    elapsed_sec: float,
    rapor_path: Path,
    hata_path: Path | None,
) -> None:
    gelen_tev_adet, gelen_tev_toplam = 0, 0.0
    giden_tl_tev_adet, giden_tl_tev_toplam = 0, 0.0
    giden_usd_tev_adet, giden_usd_tev_toplam = 0, 0.0
    iade_adet, red_adet = 0, 0
    earsiv_adet, efatura_adet = 0, 0

    for row in rows:
        yon = row[2]
        tev_val = float(row[8].replace(",", "."))
        pb, durum, belge_tipi = row[11], row[13], row[14]
        if tev_val > 0:
            if yon == "GELEN":
                gelen_tev_adet += 1
                gelen_tev_toplam += tev_val
            elif yon == "GIDEN":
                if pb == "TRY":
                    giden_tl_tev_adet += 1
                    giden_tl_tev_toplam += tev_val
                elif pb == "USD":
                    giden_usd_tev_adet += 1
                    giden_usd_tev_toplam += tev_val
        if durum == "IADE":
            iade_adet += 1
        elif durum == "RED":
            red_adet += 1
        if belge_tipi == "EARSIV":
            earsiv_adet += 1
        elif belge_tipi == "EFATURA":
            efatura_adet += 1

    print("\n" + "=" * 45 + "\nTEVKİFAT ÖZET RAPORU\n" + "=" * 45)
    print(f"Gelen Tevkifatlı Ft Adedi     : {gelen_tev_adet}")
    print(f"Gelen Tevkifatlı Tevkifat Top : {formatla_tr(gelen_tev_toplam)}")
    print("-" * 45)
    print(f"Giden Tevkifatlı TL Ft Adedi  : {giden_tl_tev_adet}")
    print(f"Giden Tevkifatlı TL Tevkifat  : {formatla_tr(giden_tl_tev_toplam)} TL")
    print("-" * 45)
    print(f"Giden Tevkifatlı USD Ft Adedi : {giden_usd_tev_adet}")
    print(f"Giden Tevkifatlı USD Tevkifat : {formatla_tr(giden_usd_tev_toplam)} USD")

    print("\n" + "=" * 45 + "\nDİĞER İŞLEMLER (İADE / RED)\n" + "=" * 45)
    print(f"İADE Ft Sayısı : {iade_adet}\nRED Ft Sayısı  : {red_adet}")

    print("\n" + "=" * 45 + "\nBELGE TİPİ DAĞILIMI (E-ARŞİV / E-FATURA)\n" + "=" * 45)
    print(f"E-Fatura Sayısı : {efatura_adet}")
    print(f"E-Arşiv Sayısı  : {earsiv_adet}")

    print("\n" + "=" * 45 + "\nİŞLEM İSTATİSTİKLERİ\n" + "=" * 45)
    print(f"Toplam Başarılı Dosya : {len(rows)}")
    print(f"Rapor Dosyası         : {rapor_path.name}")
    print(f"Toplam Süre           : {elapsed_sec:.2f} s")
    if durations:
        print(f"En Hızlı Dosya        : {min(durations):.4f} s")
        print(f"En Yavaş Dosya        : {max(durations):.4f} s")
        print(f"Ortalama Süre         : {statistics.mean(durations):.4f} s")
        print(f"Medyan Süre           : {statistics.median(durations):.4f} s")
    print("=" * 45)

    pdf_ok = sum(1 for row in rows if row[15] == "OK")
    pdf_sablon_yok = sum(1 for row in rows if row[15] == "XSLT_YOK")
    pdf_hatali = sum(1 for row in rows if row[15] == "HATA")
    islenen_xml = len(rows)
    hic_islenmeyen = bulunan_xml - islenen_xml

    print("\n" + "=" * 45 + "\nXML / PDF SAYI KARŞILAŞTIRMASI\n" + "=" * 45)
    print(f"Bulunan Toplam XML       : {bulunan_xml}")
    print(f"İşlenen (Satır Oluşan)   : {islenen_xml}")
    print(f"PDF Üretilen             : {pdf_ok}")
    print(f"Şablon Yok (PDF Yok)     : {pdf_sablon_yok}")
    print(f"PDF Üretim Hatası        : {pdf_hatali}")
    if hic_islenmeyen > 0:
        print(f"Hiç İşlenemeyen XML      : {hic_islenmeyen}")

    if hic_islenmeyen > 0 or pdf_hatali > 0:
        print(
            f"\nUYARI: {bulunan_xml} XML bulundu ama {pdf_ok} tanesi için PDF üretildi "
            f"({hic_islenmeyen} dosya hiç işlenemedi, {pdf_hatali} dosyada PDF üretimi hata verdi)."
        )

    if errors and hata_path is not None:
        print(f"\nHata Detay Dosyası       : {hata_path.name} ({len(errors)} kayıt)")
        print("İlk 10 hatalı/eksik dosya:")
        for kaynak, asama, mesaj in errors[:10]:
            print(f"   - [{asama}] {kaynak}: {mesaj}")
        if len(errors) > 10:
            print(f"   ... ve {len(errors) - 10} kayıt daha ({hata_path.name} dosyasında)")
    print("=" * 45)
