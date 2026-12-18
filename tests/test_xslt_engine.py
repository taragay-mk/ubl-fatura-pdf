"""Çift motorlu XSLT (lxml 1.0 + Saxon 2.0/3.0) dönüşüm testleri."""

from __future__ import annotations

import pytest
from lxml import etree
from saxonche import PySaxonProcessor

from ubl_fatura_pdf.xslt_engine import LazySaxon, xslt_html_uret

SAMPLE_XML = b"<Invoice><ID>INV-001</ID><Item>A</Item><Item>A</Item><Item>B</Item></Invoice>"

XSLT_10 = b"""<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <xsl:template match="/">
    <html><body><h1><xsl:value-of select="/Invoice/ID"/></h1></body></html>
  </xsl:template>
</xsl:stylesheet>
"""

XSLT_20 = b"""<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="2.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <xsl:template match="/">
    <html><body>
      <p><xsl:value-of select="string-join(distinct-values(/Invoice/Item), ',')"/></p>
    </body></html>
  </xsl:template>
</xsl:stylesheet>
"""


def test_xslt_10_lxml_and_20_saxon() -> None:
    root = etree.fromstring(SAMPLE_XML)
    cache: dict[tuple[str, str], object] = {}
    with PySaxonProcessor(license=False) as saxon_proc:
        xslt_proc = saxon_proc.new_xslt30_processor()

        html_10 = xslt_html_uret(root, XSLT_10, saxon_proc, xslt_proc, cache)
        assert "INV-001" in html_10

        html_20 = xslt_html_uret(root, XSLT_20, saxon_proc, xslt_proc, cache)
        assert "A,B" in html_20


def test_xslt_invalid_raises_both_engines() -> None:
    root = etree.fromstring(SAMPLE_XML)
    cache: dict[tuple[str, str], object] = {}
    broken_xslt = (
        b"<xsl:stylesheet version='1.0' xmlns:xsl='http://www.w3.org/1999/XSL/Transform'>"
        b"<xsl:invalid/></xsl:stylesheet>"
    )
    with PySaxonProcessor(license=False) as saxon_proc:
        xslt_proc = saxon_proc.new_xslt30_processor()
        with pytest.raises(RuntimeError, match=r"\[lxml\].*\[saxon\]"):
            xslt_html_uret(root, broken_xslt, saxon_proc, xslt_proc, cache)


def test_lazy_saxon_skips_init_for_xslt_10_and_inits_for_20() -> None:
    root = etree.fromstring(SAMPLE_XML)
    cache: dict[tuple[str, str], object] = {}
    with LazySaxon() as lazy_saxon:
        assert not lazy_saxon.initialized
        html_10 = xslt_html_uret(root, XSLT_10, lazy_saxon, None, cache)
        assert "INV-001" in html_10
        assert not lazy_saxon.initialized

        html_20 = xslt_html_uret(root, XSLT_20, lazy_saxon, None, cache)
        assert "A,B" in html_20
        assert lazy_saxon.initialized
    assert not lazy_saxon.initialized
