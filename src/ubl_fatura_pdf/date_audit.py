"""UBL-TR faturalar için VUK m. 231/5 kapsamında 7 günlük tarih kontrolü."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from rich.console import Console
from rich.table import Table

try:
    TR_TZ: dt.tzinfo = ZoneInfo("Europe/Istanbul")
except ZoneInfoNotFoundError:
    TR_TZ = dt.timezone(dt.timedelta(hours=3))

NOTE_GIDEN_LATE = "Geç Düzenleme (>7 Gün) - İnceleme Riski"
NOTE_GELEN_LATE = "Geç Düzenlenmiş (>7 Gün) - Bilgi (Satıcı Kaynaklı)"
NOTE_ON_TIME = "Süresinde (≤7 Gün)"
NOTE_SIGN_BEFORE_ISSUE = "İmza Tarihi Fatura Tarihinden Önce"
NOTE_NO_SIGNING_TIME = "SigningTime Bulunamadı"
NOTE_NO_ISSUE_DATE = "Fatura Tarihi Bulunamadı"

DATE_AUDIT_SHEET_NAME = "Fatura Tarih Kontrol (7 Gün)"
DATE_AUDIT_HEADERS = [
    "Yön (Giden/Gelen)",
    "Fatura No",
    "Fatura Üzeri Tarih",
    "Fiilen Kesildiği Tarih",
    "Fark (Gün)",
    "Durum / Risk Notu",
]

_HDR_FILL = PatternFill("solid", fgColor="1F4E78")
_HDR_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_REG_FONT = Font(name="Calibri", size=10)
_GIDEN_LATE_FILL = PatternFill("solid", fgColor="FFC7CE")
_GIDEN_LATE_FONT = Font(name="Calibri", size=10, bold=True, color="9C0006")
_GELEN_LATE_FILL = PatternFill("solid", fgColor="FFEB9C")
_GELEN_LATE_FONT = Font(name="Calibri", size=10, bold=True, color="9C6500")
_THIN = Side(border_style="thin", color="BFBFBF")
_SEP_BOTTOM = Side(border_style="thick", color="1F4E78")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_BORDER_TRANSITION = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_SEP_BOTTOM)


@dataclass(frozen=True, slots=True)
class DateAuditRow:
    yon: str  # "Giden" | "Gelen" | "Bilinmeyen"
    fatura_no: str
    fatura_tarih: str
    fiili_tarih: str
    fark_gun: int | None
    durum_notu: str

    @property
    def is_late(self) -> bool:
        return self.fark_gun is not None and self.fark_gun > 7


def parse_issue_datetime(issue_date: str, issue_time: str = "") -> dt.datetime | None:
    date_s = (issue_date or "").strip()
    if not date_s:
        return None
    try:
        parsed_date = dt.date.fromisoformat(date_s[:10])
    except ValueError:
        return None

    hh, mm, ss = 0, 0, 0
    time_s = (issue_time or "").strip()
    if time_s:
        m = re.match(r"^(\d{2}):(\d{2})(?::(\d{2}))?", time_s)
        if m:
            hh = min(int(m.group(1)), 23)
            mm = min(int(m.group(2)), 59)
            ss = min(int(m.group(3) or 0), 59)
    return dt.datetime(parsed_date.year, parsed_date.month, parsed_date.day, hh, mm, ss)


def parse_signing_datetime(signing_time: str, use_utc: bool = False) -> dt.datetime | None:
    raw = (signing_time or "").strip()
    if not raw:
        return None
    normalized = re.sub(r"\.(\d{6})\d+", r".\1", raw)
    if normalized.endswith(("Z", "z")):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(normalized)
    except ValueError:
        return None

    target_tz = dt.UTC if use_utc else TR_TZ
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=target_tz)
    return parsed.astimezone(target_tz)


def _normalize_yon_label(raw_yon: str) -> str:
    low = (raw_yon or "").strip().lower()
    if low == "gelen":
        return "Gelen"
    if low == "giden":
        return "Giden"
    return "Bilinmeyen"


def evaluate_invoice_date_audit(
    yon: str,
    fatura_no: str,
    issue_date: str,
    issue_time: str,
    signing_time: str,
    use_utc: bool = False,
) -> DateAuditRow:
    yon_label = _normalize_yon_label(yon)
    issue_dt = parse_issue_datetime(issue_date, issue_time)
    signing_dt = parse_signing_datetime(signing_time, use_utc=use_utc)

    fatura_str = issue_dt.strftime("%Y-%m-%d %H:%M:%S") if issue_dt else "-"
    fiili_str = signing_dt.strftime("%Y-%m-%d %H:%M:%S") if signing_dt else "-"

    if issue_dt is None:
        return DateAuditRow(yon_label, fatura_no, fatura_str, fiili_str, None, NOTE_NO_ISSUE_DATE)
    if signing_dt is None:
        return DateAuditRow(yon_label, fatura_no, fatura_str, fiili_str, None, NOTE_NO_SIGNING_TIME)

    fark_gun = (signing_dt.date() - issue_dt.date()).days
    if fark_gun > 7:
        not_str = NOTE_GIDEN_LATE if yon_label == "Giden" else NOTE_GELEN_LATE
    elif fark_gun < 0:
        not_str = NOTE_SIGN_BEFORE_ISSUE
    else:
        not_str = NOTE_ON_TIME

    return DateAuditRow(yon_label, fatura_no, fatura_str, fiili_str, fark_gun, not_str)


def _print_direction_table(
    console: Console,
    rows: list[DateAuditRow],
    yon_label: str,
    tz_label: str,
) -> None:
    if yon_label == "Giden":
        tbl = Table(
            title=(
                f"ALARM (VUK m. 231/5): 7 Günü Aşan GİDEN Faturalar ({len(rows)} Adet) [{tz_label}]"
            ),
            border_style="red",
            header_style="bold white on red",
        )
        style = "bold red"
    else:
        tbl = Table(
            title=(
                f"BİLGİ / UYARI (VUK m. 231/5): 7 Günü Aşan GELEN Faturalar "
                f"({len(rows)} Adet) [{tz_label}]"
            ),
            border_style="yellow",
            header_style="bold black on yellow",
        )
        style = "bold yellow"

    tbl.add_column("Yön", style=style, no_wrap=True)
    tbl.add_column("Fatura No", style=style, no_wrap=True)
    tbl.add_column("Fatura Üzeri Tarih", justify="center", style=style)
    tbl.add_column("Fiilen Kesildiği Tarih", justify="center", style=style)
    tbl.add_column("Fark (Gün)", justify="right", style=style, no_wrap=True)
    tbl.add_column("Durum / Risk Notu", style=style)

    for r in rows:
        tbl.add_row(
            r.yon, r.fatura_no, r.fatura_tarih, r.fiili_tarih, str(r.fark_gun), r.durum_notu
        )
    console.print(tbl)


def print_date_audit_tables(
    console: Console,
    rows: list[DateAuditRow],
    use_utc: bool = False,
) -> None:
    tz_label = "UTC" if use_utc else "Europe/Istanbul"
    giden_late = [r for r in rows if r.is_late and r.yon == "Giden"]
    gelen_late = [r for r in rows if r.is_late and r.yon != "Giden"]
    if giden_late:
        _print_direction_table(console, giden_late, "Giden", tz_label)
    if gelen_late:
        _print_direction_table(console, gelen_late, "Gelen", tz_label)


def write_date_audit_sheet(wb: openpyxl.Workbook, rows: list[DateAuditRow]) -> None:
    ws = wb.create_sheet(DATE_AUDIT_SHEET_NAME)
    ws.append(DATE_AUDIT_HEADERS)

    for r in rows:
        ws.append(
            [
                r.yon,
                r.fatura_no,
                r.fatura_tarih,
                r.fiili_tarih,
                r.fark_gun if r.fark_gun is not None else "-",
                r.durum_notu,
            ]
        )

    for r_idx, xl_row in enumerate(ws.iter_rows(), start=1):
        row_pos = r_idx - 2
        audit_row = rows[row_pos] if row_pos >= 0 else None
        is_yon_transition = (
            audit_row is not None
            and row_pos + 1 < len(rows)
            and audit_row.yon != rows[row_pos + 1].yon
        )
        row_border = _BORDER_TRANSITION if is_yon_transition else _BORDER
        for c_idx, cell in enumerate(xl_row, start=1):
            cell.border = row_border
            if r_idx == 1:
                cell.fill = _HDR_FILL
                cell.font = _HDR_FONT
                cell.alignment = Alignment(horizontal="center", vertical="center")
                continue

            if audit_row is not None and audit_row.is_late:
                if audit_row.yon == "Giden":
                    cell.fill = _GIDEN_LATE_FILL
                    cell.font = _GIDEN_LATE_FONT
                else:
                    cell.fill = _GELEN_LATE_FILL
                    cell.font = _GELEN_LATE_FONT
            else:
                cell.font = _REG_FONT

            if c_idx == 5:
                cell.alignment = Alignment(
                    horizontal="right" if isinstance(cell.value, int) else "center"
                )
            elif c_idx in (1, 3, 4):
                cell.alignment = Alignment(horizontal="center")

    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = max((len(str(cell.value or "")) for cell in col), default=10)
        ws.column_dimensions[col_letter].width = min(max(max_len + 4, 14), 60)

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:F{max(1, ws.max_row)}"
