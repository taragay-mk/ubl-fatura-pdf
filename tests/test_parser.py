"""UBL-TR XML ayrıştırma birim testleri."""

from __future__ import annotations

import base64

from ubl_fatura_pdf.parser import find_valid_xslt, parse_invoice_xml, safe_float, temiz_isim

SAMPLE_XSLT_10 = b"""<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <xsl:template match="/"><html><body>OK</body></html></xsl:template>
</xsl:stylesheet>
"""


def make_invoice_xml(
    *,
    profile_id: str = "TICARIFATURA",
    invoice_type: str = "SATIS",
    supplier_vkn: str = "1111111111",
    customer_vkn: str = "2222222222",
    use_person_supplier: bool = False,
    with_xslt: bool = True,
    withholding: bool = False,
) -> bytes:
    if use_person_supplier:
        supplier_name_xml = (
            "<cac:Person><cbc:FirstName>AHMET</cbc:FirstName>"
            "<cbc:FamilyName>YILMAZ</cbc:FamilyName></cac:Person>"
        )
    else:
        supplier_name_xml = (
            "<cac:PartyLegalEntity>"
            "<cbc:RegistrationName>ORNEK TEDARIKCI A.S.</cbc:RegistrationName>"
            "</cac:PartyLegalEntity>"
        )

    xslt_xml = ""
    if with_xslt:
        b64 = base64.b64encode(SAMPLE_XSLT_10).decode("ascii")
        xslt_xml = (
            "<cac:AdditionalDocumentReference>"
            "<cbc:DocumentTypeCode>XSLT</cbc:DocumentTypeCode>"
            f"<cac:Attachment><cbc:EmbeddedDocumentBinaryObject>{b64}"
            "</cbc:EmbeddedDocumentBinaryObject></cac:Attachment>"
            "</cac:AdditionalDocumentReference>"
        )

    withholding_xml = "<cac:WithholdingTaxTotal/>" if withholding else ""
    payable = "1080.00" if withholding else "1200.00"

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Invoice xmlns="urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
         xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
         xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2">
  <cbc:ProfileID>{profile_id}</cbc:ProfileID>
  <cbc:ID>ABC2026000000001</cbc:ID>
  <cbc:IssueDate>2026-11-12</cbc:IssueDate>
  <cbc:InvoiceTypeCode>{invoice_type}</cbc:InvoiceTypeCode>
  <cbc:DocumentCurrencyCode>TRY</cbc:DocumentCurrencyCode>
  {xslt_xml}
  <cac:AccountingSupplierParty>
    <cac:Party>
      <cac:PartyIdentification>
        <cbc:ID schemeID="VKN">{supplier_vkn}</cbc:ID>
      </cac:PartyIdentification>
      {supplier_name_xml}
      <cac:PartyTaxScheme>
        <cac:TaxScheme><cbc:Name>KADIKOY</cbc:Name></cac:TaxScheme>
      </cac:PartyTaxScheme>
    </cac:Party>
  </cac:AccountingSupplierParty>
  <cac:AccountingCustomerParty>
    <cac:Party>
      <cac:PartyIdentification>
        <cbc:ID schemeID="VKN">{customer_vkn}</cbc:ID>
      </cac:PartyIdentification>
      <cac:PartyLegalEntity>
        <cbc:RegistrationName>ORNEK MUSTERI LTD. STI.</cbc:RegistrationName>
      </cac:PartyLegalEntity>
    </cac:Party>
  </cac:AccountingCustomerParty>
  <cac:TaxTotal><cbc:TaxAmount currencyID="TRY">200.00</cbc:TaxAmount></cac:TaxTotal>
  {withholding_xml}
  <cac:LegalMonetaryTotal>
    <cbc:LineExtensionAmount currencyID="TRY">1000.00</cbc:LineExtensionAmount>
    <cbc:TaxInclusiveAmount currencyID="TRY">1200.00</cbc:TaxInclusiveAmount>
    <cbc:PayableAmount currencyID="TRY">{payable}</cbc:PayableAmount>
  </cac:LegalMonetaryTotal>
</Invoice>""".encode()


def test_parse_gelen_efatura_and_xslt() -> None:
    xml_bytes = make_invoice_xml()
    root, ns, inv = parse_invoice_xml(xml_bytes, aktif_vkn="2222222222")
    assert inv.yon == "GELEN"
    assert inv.belge_tipi == "EFATURA"
    assert inv.karsi_vkn == "1111111111"
    assert inv.unvan == "ORNEK TEDARIKCI A.S."
    assert inv.yil == "2026"
    assert inv.ay == "11"
    assert find_valid_xslt(root, ns) is not None


def test_parse_earsiv_person_and_tevkifat() -> None:
    xml_bytes = make_invoice_xml(
        profile_id="EARSIVFATURA",
        invoice_type="TEVKIFAT",
        use_person_supplier=True,
        with_xslt=False,
        withholding=True,
    )
    root, ns, inv = parse_invoice_xml(xml_bytes, aktif_vkn="2222222222")
    assert inv.belge_tipi == "EARSIV"
    assert inv.durum == "TEVKIFAT"
    assert inv.prefix == "TEVKIFAT_"
    assert inv.unvan == "AHMET YILMAZ"
    assert inv.tevkifat == 120.0
    assert find_valid_xslt(root, ns) is None


def test_helpers() -> None:
    assert safe_float("123,45") == 123.45
    assert safe_float(None, 1.0) == 1.0
    assert temiz_isim('A/B:C*?"<>|  LTD') == "ABC LTD"
    assert temiz_isim("...") == "BILINMEYEN"
