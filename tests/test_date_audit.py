"""VUK m. 231/5 7 günlük tarih kontrolü ve XLSX ek sekme birim testleri."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import openpyxl
from rich.console import Console
from saxonche import PySaxonProcessor

from tests.test_workflow import _FakePage
from ubl_fatura_pdf.date_audit import (
    DATE_AUDIT_HEADERS,
    DATE_AUDIT_SHEET_NAME,
    NOTE_GELEN_LATE,
    NOTE_GIDEN_LATE,
    NOTE_ON_TIME,
    evaluate_invoice_date_audit,
    print_date_audit_tables,
)
from ubl_fatura_pdf.parser import parse_invoice_xml
from ubl_fatura_pdf.report import write_summary_xlsx
from ubl_fatura_pdf.worker import _process_single_invoice, discover_sources


def _make_signed_invoice(
    *,
    invoice_id: str,
    supplier_vkn: str,
    customer_vkn: str,
    issue_date: str,
    issue_time: str,
    signing_time: str,
) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
         xmlns:ext="urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2">
  <ext:UBLExtensions>
    <ext:UBLExtension>
      <ext:ExtensionContent>
        <ds:Signature xmlns:ds="http://www.w3.org/2000/09/xmldsig#">
          <ds:Object>
            <xades:QualifyingProperties xmlns:xades="http://uri.etsi.org/01903/v1.3.2#">
              <xades:SignedProperties>
                <xades:SignedSignatureProperties>
                  <xades:SigningTime>{signing_time}</xades:SigningTime>
                </xades:SignedSignatureProperties>
              </xades:SignedProperties>
            </xades:QualifyingProperties>
          </ds:Object>
        </ds:Signature>
      </ext:ExtensionContent>
    </ext:UBLExtension>
  </ext:UBLExtensions>
  <cbc:ProfileID>TICARIFATURA</cbc:ProfileID>
  <cbc:ID>{invoice_id}</cbc:ID>
  <cbc:IssueDate>{issue_date}</cbc:IssueDate>
  <cbc:IssueTime>{issue_time}</cbc:IssueTime>
  <cbc:InvoiceTypeCode>SATIS</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>TRY</cbc:DocumentCurrencyCode>
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PartyIdentification>
        <cbc:ID schemeID="VKN">{supplier_vkn}</cbc:ID>
      </cac:PartyIdentification>
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>ORNEK TEDARIKCI A.S.</cbc:RegistrationName>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty>
    <cac:Party>
      <cac:PartyIdentification>
        <cbc:ID schemeID="VKN">{customer_vkn}</cbc:ID>
      </cac:PartyIdentification>
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>ORNEK MUSTERI A.S.</cbc:RegistrationName>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingCustomerParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="TRY">200.00</cbc:TaxAmount></cac:TaxTotal>
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="TRY">1000.00</cbc:LineExtensionAmount>
    <cbc:TaxInclusiveAmount currencyID="TRY">1200.00</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="TRY">1200.00</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
</Invoice>""".encode()


def test_parse_extracts_issue_time_and_signing_time() -> None:
    xml_bytes = _make_signed_invoice(
        invoice_id="GID2026000000001",
        supplier_vkn="1111111111",
        customer_vkn="2222222222",
        issue_date="2026-11-01",
        issue_time="10:30:00",
        signing_time="2026-11-08T22:00:00Z",
    )
    _, _, inv = parse_invoice_xml(xml_bytes, aktif_vkn="1111111111")
    assert inv.yon == "GIDEN"
    assert inv.issue_time == "10:30:00"
    assert inv.signing_time == "2026-11-08T22:00:00Z"
    assert inv.root_tag == "Invoice"


def test_date_audit_istanbul_vs_utc_and_xlsx_export(tmp_path: Path) -> None:
    giden_xml = _make_signed_invoice(
        invoice_id="GID2026000000001",
        supplier_vkn="1111111111",
        customer_vkn="2222222222",
        issue_date="2026-11-01",
        issue_time="10:30:00",
        signing_time="2026-11-08T22:00:00Z",  # Istanbul: 2026-11-09 01:00:00 => +8 gün
    )
    gelen_xml = _make_signed_invoice(
        invoice_id="GEL2026000000002",
        supplier_vkn="3333333333",
        customer_vkn="1111111111",
        issue_date="2026-11-01",
        issue_time="08:00:00",
        signing_time="2026-11-12T14:00:00+03:00",  # +11 gün
    )

    fake_page = _FakePage()
    cache: dict[tuple[str, str], object] = {}
    csv_rows: list[list[str]] = []
    audit_rows = []

    with PySaxonProcessor(license=False) as saxon_proc:
        xslt_proc = saxon_proc.new_xslt30_processor()
        for xml_b in (giden_xml, gelen_xml):
            row, err, d_row = _process_single_invoice(
                xml_b, fake_page, tmp_path, "1111111111", saxon_proc, xslt_proc, cache
            )
            assert err is None
            assert row is not None
            assert d_row is not None
            csv_rows.append(row)
            audit_rows.append(d_row)

    assert audit_rows[0].yon == "Giden"
    assert audit_rows[0].fark_gun == 8
    assert audit_rows[0].durum_notu == NOTE_GIDEN_LATE
    assert audit_rows[1].yon == "Gelen"
    assert audit_rows[1].fark_gun == 11
    assert audit_rows[1].durum_notu == NOTE_GELEN_LATE

    # --utc opsiyonu ile aynı Giden faturası +7 gün (süresinde)
    utc_row = evaluate_invoice_date_audit(
        yon="GIDEN",
        fatura_no="GID2026000000001",
        issue_date="2026-11-01",
        issue_time="10:30:00",
        signing_time="2026-11-08T22:00:00Z",
        use_utc=True,
    )
    assert utc_row.fark_gun == 7
    assert utc_row.durum_notu == NOTE_ON_TIME

    # Timezone-naive local integrator SigningTime stays in Europe/Istanbul instead of shifting +3h
    naive_row = evaluate_invoice_date_audit(
        yon="GIDEN",
        fatura_no="GID2026000000009",
        issue_date="2026-11-01",
        issue_time="10:00:00",
        signing_time="2026-11-08T23:30:00",
        use_utc=False,
    )
    assert naive_row.fiili_tarih == "2026-11-08 23:30:00"
    assert naive_row.fark_gun == 7
    assert naive_row.durum_notu == NOTE_ON_TIME

    xlsx_path = tmp_path / "ozet.xlsx"
    write_summary_xlsx(xlsx_path, csv_rows, audit_rows)
    wb = openpyxl.load_workbook(xlsx_path)
    assert "Fatura Özeti" in wb.sheetnames
    assert DATE_AUDIT_SHEET_NAME in wb.sheetnames

    ws = wb[DATE_AUDIT_SHEET_NAME]
    assert [c.value for c in ws[1]] == DATE_AUDIT_HEADERS
    assert ws["A2"].value == "Giden"
    assert ws["E2"].value == 8
    assert ws["F2"].value == NOTE_GIDEN_LATE
    assert ws["A2"].font.bold is True
    assert ws["A2"].font.color.rgb.endswith("9C0006")
    assert ws["A2"].fill.fgColor.rgb.endswith("FFC7CE")
    assert ws["A2"].border.bottom.style == "thick"
    assert ws["F2"].border.bottom.color.rgb.endswith("1F4E78")

    assert ws["A3"].value == "Gelen"
    assert ws["E3"].value == 11
    assert ws["F3"].value == NOTE_GELEN_LATE
    assert ws["A3"].font.bold is True
    assert ws["A3"].font.color.rgb.endswith("9C6500")
    assert ws["A3"].fill.fgColor.rgb.endswith("FFEB9C")
    assert ws["A3"].border.bottom.style == "thin"

    ws_ozet = wb["Fatura Özeti"]
    assert ws_ozet["A2"].border.bottom.style == "thick"
    assert ws_ozet["P2"].border.bottom.color.rgb.endswith("1F4E78")
    assert ws_ozet["A3"].border.bottom.style == "thin"

    buf = io.StringIO()
    print_date_audit_tables(Console(file=buf, force_terminal=False, width=95), audit_rows)
    out = buf.getvalue()
    assert "GID2026000000001" in out
    assert "GEL2026000000002" in out
    assert "…" not in out


def test_discover_sources_skips_macosx(tmp_path: Path) -> None:
    xml_b = _make_signed_invoice(
        invoice_id="OK1",
        supplier_vkn="1111111111",
        customer_vkn="2222222222",
        issue_date="2026-11-01",
        issue_time="09:00:00",
        signing_time="2026-11-01T10:00:00Z",
    )
    with zipfile.ZipFile(tmp_path / "pack.zip", "w") as zf:
        zf.writestr("valid.xml", xml_b)
        zf.writestr("__MACOSX/._valid.xml", xml_b)

    sources = discover_sources(tmp_path)
    assert [s.display_name for s in sources] == ["pack.zip::valid.xml"]
