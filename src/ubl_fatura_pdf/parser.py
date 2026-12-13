"""UBL-TR e-Fatura / e-Arşiv XML ayrıştırma yardımcıları."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Any

from lxml import etree

DEFAULT_NS = {
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
}


@dataclass(slots=True)
class ParsedInvoice:
    tarih: str
    fatura_no: str
    yon: str
    karsi_vkn: str
    unvan: str
    vergi_dairesi: str
    mal_hizmet: float
    kdv: float
    tevkifat: float
    vergiler_dahil: float
    odenecek: float
    para_birimi: str
    kur: float
    durum: str
    belge_tipi: str
    prefix: str
    issue_time: str = ""
    signing_time: str = ""
    root_tag: str = "Invoice"

    @property
    def yil(self) -> str:
        return self.tarih[:4] if len(self.tarih) >= 4 else "0000"

    @property
    def ay(self) -> str:
        return self.tarih[5:7] if len(self.tarih) >= 7 else "00"

    @property
    def base_filename(self) -> str:
        tarih_compact = self.tarih.replace("-", "")
        return f"{self.prefix}{tarih_compact}_{self.fatura_no}_{self.karsi_vkn}_{self.unvan}"

    def to_csv_row(self, pdf_durum: str) -> list[str]:
        return [
            self.tarih,
            self.fatura_no,
            self.yon,
            self.karsi_vkn,
            self.unvan,
            self.vergi_dairesi,
            f"{self.mal_hizmet:.2f}".replace(".", ","),
            f"{self.kdv:.2f}".replace(".", ","),
            f"{self.tevkifat:.2f}".replace(".", ","),
            f"{self.vergiler_dahil:.2f}".replace(".", ","),
            f"{self.odenecek:.2f}".replace(".", ","),
            self.para_birimi,
            f"{self.kur:.4f}".replace(".", ","),
            self.durum,
            self.belge_tipi,
            pdf_durum,
        ]


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if isinstance(value, list) and value:
            value = value[0]
        if value is None or str(value).strip() == "":
            return default
        return float(str(value).replace(",", "."))
    except (ValueError, TypeError):
        return default


def temiz_isim(metin: str, max_len: int = 50) -> str:
    if not metin:
        return "BILINMEYEN"
    temiz = re.sub(r"\s+", " ", str(metin)).strip()
    temiz = re.sub(r'[\\/*?:"<>|]', "", temiz)
    if not temiz or re.match(r"^[.\s\-]+$", temiz):
        return "BILINMEYEN"
    return temiz[:max_len].strip()


def get_ns(root: etree._Element) -> dict[str, str]:
    ns = {k: v for k, v in root.nsmap.items() if k is not None}
    if None in root.nsmap and root.nsmap[None]:
        ns["default"] = root.nsmap[None]
    for prefix, uri in DEFAULT_NS.items():
        ns.setdefault(prefix, uri)
    return ns


def veri_cek_vkn(element: etree._Element | None, ns: dict[str, str]) -> str:
    if element is None:
        return ""
    paths = [
        './/cac:PartyIdentification/cbc:ID[@schemeID="VKN"]/text()',
        './/cac:PartyIdentification/cbc:ID[@schemeID="TCKN"]/text()',
    ]
    for path in paths:
        res = element.xpath(path, namespaces=ns)
        if res:
            return str(res[0]).strip()
    return "0000000000"


def veri_cek_unvan(element: etree._Element | None, ns: dict[str, str]) -> str:
    if element is None:
        return "BILINMEYEN"
    adaylar: list[str] = []
    reg = element.xpath("./cac:PartyLegalEntity/cbc:RegistrationName/text()", namespaces=ns)
    adaylar.extend([str(n).strip() for n in reg if str(n).strip()])
    pnames = element.xpath("./cac:PartyName/cbc:Name/text()", namespaces=ns)
    adaylar.extend([str(n).strip() for n in pnames if str(n).strip()])
    fname = element.xpath("./cac:Person/cbc:FirstName/text()", namespaces=ns)
    lname = element.xpath("./cac:Person/cbc:FamilyName/text()", namespaces=ns)
    if fname and lname:
        adaylar.append(f"{fname[0]} {lname[0]}".strip())
    gecerli = [a for a in adaylar if len(re.sub(r"[.\s\-/\\,]", "", a)) >= 2]
    if not gecerli:
        return "BILINMEYEN"
    gecerli.sort(key=len, reverse=True)
    return gecerli[0]


def find_valid_xslt(root: etree._Element, ns: dict[str, str]) -> bytes | None:
    """Belgeye gömülü XSLT şablonunu bulur ve decode edilmiş bytes olarak döndürür."""
    xslt_nodes = root.xpath(
        "//cac:AdditionalDocumentReference"
        '[cbc:DocumentTypeCode="XSLT" or cbc:DocumentTypeCode="xslt"]',
        namespaces=ns,
    )
    if not xslt_nodes:
        xslt_nodes = root.xpath("//cac:AdditionalDocumentReference", namespaces=ns)
    for node in xslt_nodes:
        try:
            b64 = node.xpath(".//cbc:EmbeddedDocumentBinaryObject/text()", namespaces=ns)
            if not b64:
                continue
            decoded = base64.b64decode(b64[0])
            if b"<" not in decoded:
                continue
            temp_root = etree.XML(decoded, parser=etree.XMLParser(recover=True))
            if temp_root is not None and any(
                x in temp_root.tag.lower() for x in ("stylesheet", "transform")
            ):
                return decoded
        except Exception:
            continue
    return None


def _extract_signing_time(root: etree._Element) -> str:
    res = root.xpath(
        ".//*[local-name()='SignedSignatureProperties']//*[local-name()='SigningTime']/text()"
    )
    if not res:
        res = root.xpath(".//*[local-name()='SigningTime']/text()")
    for val in res:
        txt = str(val).strip()
        if txt:
            return txt
    return ""


def parse_invoice_xml(
    xml_bytes: bytes, aktif_vkn: str
) -> tuple[etree._Element, dict[str, str], ParsedInvoice]:
    """Ham UBL-TR XML baytlarını ayrıştırıp (root, ns, ParsedInvoice) döndürür."""
    root = etree.fromstring(xml_bytes, parser=etree.XMLParser(recover=True))
    if root is None:
        raise ValueError("Geçersiz veya boş XML içeriği")
    ns = get_ns(root)

    f_no = str((root.xpath("/*/cbc:ID/text()", namespaces=ns) or ["000"])[0]).strip()
    tarih_ham = str(
        (root.xpath("/*/cbc:IssueDate/text()", namespaces=ns) or ["0000-00-00"])[0]
    ).strip()
    issue_time_ham = str((root.xpath("/*/cbc:IssueTime/text()", namespaces=ns) or [""])[0]).strip()
    signing_time_ham = _extract_signing_time(root)
    root_tag = root.tag.split("}")[-1] if "}" in root.tag else root.tag

    cust_node = root.xpath("//cac:AccountingCustomerParty/cac:Party", namespaces=ns)
    supp_node = root.xpath("//cac:AccountingSupplierParty/cac:Party", namespaces=ns)
    c_vkn = veri_cek_vkn(cust_node[0], ns) if cust_node else ""
    s_vkn = veri_cek_vkn(supp_node[0], ns) if supp_node else ""

    if s_vkn == aktif_vkn:
        yon = "GIDEN"
        karsi_node = cust_node[0] if cust_node else None
        karsi_vkn = c_vkn
    elif c_vkn == aktif_vkn:
        yon = "GELEN"
        karsi_node = supp_node[0] if supp_node else None
        karsi_vkn = s_vkn
    else:
        yon = "BILINMEYEN"
        karsi_node = cust_node[0] if cust_node else None
        karsi_vkn = c_vkn

    unvan_temiz = temiz_isim(veri_cek_unvan(karsi_node, ns))
    vd_adaylar = (
        karsi_node.xpath(".//cac:PartyTaxScheme/cac:TaxScheme/cbc:Name/text()", namespaces=ns)
        if karsi_node is not None
        else []
    )
    vergi_dairesi = temiz_isim(" ".join(str(v) for v in vd_adaylar)) if vd_adaylar else "-"

    pb = str((root.xpath("/*/cbc:DocumentCurrencyCode/text()", namespaces=ns) or ["TRY"])[0])
    kur_val = (
        1.0
        if pb == "TRY"
        else safe_float(
            root.xpath(
                './/*[contains(local-name(), "ExchangeRate")]/cbc:CalculationRate/text()',
                namespaces=ns,
            )
        )
    )

    mal_hizmet_val = safe_float(
        root.xpath("./cac:LegalMonetaryTotal/cbc:LineExtensionAmount/text()", namespaces=ns)
    )
    kdv_val = safe_float(root.xpath("./cac:TaxTotal/cbc:TaxAmount/text()", namespaces=ns))
    vergiler_dahil_val = safe_float(
        root.xpath("./cac:LegalMonetaryTotal/cbc:TaxInclusiveAmount/text()", namespaces=ns)
    )
    odenecek_val = safe_float(
        root.xpath("./cac:LegalMonetaryTotal/cbc:PayableAmount/text()", namespaces=ns)
    )

    type_code = str((root.xpath("/*/cbc:InvoiceTypeCode/text()", namespaces=ns) or [""])[0]).upper()
    is_app_response = root.tag.split("}")[-1] == "ApplicationResponse"
    profile_id_ham = str(
        (root.xpath("/*/cbc:ProfileID/text()", namespaces=ns) or ["NORMAL"])[0]
    ).upper()

    prefix = ""
    final_durum = profile_id_ham
    belge_tipi = "EARSIV" if "EARSIV" in profile_id_ham else "EFATURA"

    if type_code == "IADE":
        prefix, final_durum = "IADE_", "IADE"
    elif type_code == "TEVKIFAT" or root.xpath(".//cac:WithholdingTaxTotal", namespaces=ns):
        prefix, final_durum = "TEVKIFAT_", "TEVKIFAT"
    elif is_app_response:
        final_durum = "UYGULAMA_YANITI"

    if is_app_response:
        res_code = root.xpath(
            "//cac:DocumentResponse/cac:Response/cbc:ResponseCode/text()", namespaces=ns
        )
        if res_code and any(x in str(res_code[0]).upper() for x in ("RED", "REJECT")):
            prefix, final_durum = "RED_", "RED"

    tevkifat_val = round(vergiler_dahil_val - odenecek_val, 2) if final_durum == "TEVKIFAT" else 0.0

    invoice = ParsedInvoice(
        tarih=tarih_ham,
        fatura_no=f_no,
        yon=yon,
        karsi_vkn=karsi_vkn,
        unvan=unvan_temiz,
        vergi_dairesi=vergi_dairesi,
        mal_hizmet=mal_hizmet_val,
        kdv=kdv_val,
        tevkifat=tevkifat_val,
        vergiler_dahil=vergiler_dahil_val,
        odenecek=odenecek_val,
        para_birimi=pb,
        kur=kur_val,
        durum=final_durum,
        belge_tipi=belge_tipi,
        prefix=prefix,
        issue_time=issue_time_ham,
        signing_time=signing_time_ham,
        root_tag=root_tag,
    )
    return root, ns, invoice
