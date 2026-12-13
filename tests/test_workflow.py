"""Kaynak keşfi (düz XML, ZIP, iç-içe ZIP) ve tekil işleme akış testleri."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from saxonche import PySaxonProcessor

from tests.test_parser import make_invoice_xml
from ubl_fatura_pdf.worker import _launch_chromium, discover_sources, faturayi_isle_tekil


class _FakePage:
    def emulate_media(self, media: str) -> None:
        self.media = media

    def set_content(self, html: str, wait_until: str, timeout: int) -> None:
        self.html = html

    def pdf(self, path: str, format: str, print_background: bool) -> None:
        Path(path).write_bytes(b"%PDF-1.4 FAKE")


def test_discover_plain_zip_and_nested_zip(tmp_path: Path) -> None:
    xml_bytes = make_invoice_xml()

    (tmp_path / "plain.xml").write_bytes(xml_bytes)

    inner_buf = io.BytesIO()
    with zipfile.ZipFile(inner_buf, "w") as inner_zf:
        inner_zf.writestr("nested.xml", xml_bytes)

    with zipfile.ZipFile(tmp_path / "bundle.zip", "w") as outer_zf:
        outer_zf.writestr("direct.xml", xml_bytes)
        outer_zf.writestr("inner.zip", inner_buf.getvalue())

    sources = discover_sources(tmp_path)
    names = [s.display_name for s in sources]
    assert len(sources) == 3
    assert "plain.xml" in names
    assert "bundle.zip::direct.xml" in names
    assert "bundle.zip::nested.xml" in names


def test_faturayi_isle_tekil_creates_tree_and_pdf(tmp_path: Path) -> None:
    xml_bytes = make_invoice_xml(with_xslt=True)
    fake_page = _FakePage()
    cache: dict[tuple[str, str], object] = {}

    with PySaxonProcessor(license=False) as saxon_proc:
        xslt_proc = saxon_proc.new_xslt30_processor()
        row, err = faturayi_isle_tekil(
            xml_bytes,
            fake_page,
            tmp_path,
            "2222222222",
            saxon_proc,
            xslt_proc,
            cache,
        )

    assert err is None
    assert row is not None
    assert row[15] == "OK"
    expected_dir = tmp_path / "EFATURA" / "GELEN" / "2026" / "11"
    assert len(list(expected_dir.glob("*.xml"))) == 1
    assert len(list(expected_dir.glob("*.pdf"))) == 1


def test_launch_chromium_falls_back_to_system_browser(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class _FakeChromium:
        def launch(self, **kwargs):
            calls.append(kwargs)
            if "executable_path" not in kwargs:
                raise RuntimeError("Executable doesn't exist")
            return "SYSTEM_BROWSER"

    class _FakePlaywright:
        chromium = _FakeChromium()

    monkeypatch.setattr("ubl_fatura_pdf.worker._find_system_chromium", lambda: "/usr/bin/chromium")
    res = _launch_chromium(_FakePlaywright())
    assert res == "SYSTEM_BROWSER"
    assert calls == [{"headless": True}, {"executable_path": "/usr/bin/chromium", "headless": True}]
