"""Çift motorlu (lxml XSLT 1.0 + Saxon XSLT 2.0/3.0) HTML dönüşüm motoru."""

from __future__ import annotations

import hashlib
import re
from typing import Any

from lxml import etree


def kisa_hata(exc: Exception, limit: int = 250) -> str:
    """Çok satırlı (özellikle Saxon) hata mesajlarını tek satıra indirir."""
    return re.sub(r"\s+", " ", f"{type(exc).__name__}: {exc}").strip()[:limit]


class LazySaxon:
    """SaxonC-HE işlemcisini yalnızca gerçekten gerektiğinde (XSLT 2.0/3.0 veya fallback) başlatır."""

    def __init__(self) -> None:
        self._saxon_proc: Any = None
        self._xslt_proc: Any = None

    @property
    def initialized(self) -> bool:
        return self._saxon_proc is not None

    def get(self) -> tuple[Any, Any]:
        if self._saxon_proc is None:
            from saxonche import PySaxonProcessor

            self._saxon_proc = PySaxonProcessor(license=False).__enter__()
            self._xslt_proc = self._saxon_proc.new_xslt30_processor()
        return self._saxon_proc, self._xslt_proc

    def __enter__(self) -> LazySaxon:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._saxon_proc is not None:
            self._saxon_proc.__exit__(exc_type, exc, tb)
            self._saxon_proc = None
            self._xslt_proc = None


def xslt_html_uret(
    root: etree._Element,
    xslt_bytes: bytes,
    saxon_proc: Any,
    xslt_proc: Any,
    xslt_cache: dict[tuple[str, str], Any],
) -> str:
    """Gömülü XSLT ile faturayı HTML'e çevirir.

    - version="1.x" ise önce lxml, başarısız olursa Saxon denenir.
    - Diğer sürümlerde (2.0/3.0) önce Saxon, başarısız olursa lxml denenir.
    - Derlenmiş şablonlar ve derleme hataları (hash, motor) anahtarıyla önbelleğe alınır.
    """
    match = re.search(
        rb'<(?:[\w.-]+:)?(?:stylesheet|transform)\b[^>]*?\bversion\s*=\s*["\']([\d.]+)["\']',
        xslt_bytes[:5000],
    )
    surum = match.group(1).decode() if match else "1.0"
    sira = ("lxml", "saxon") if surum.startswith("1") else ("saxon", "lxml")
    anahtar = hashlib.md5(xslt_bytes).hexdigest()
    hatalar: list[str] = []

    for motor in sira:
        try:
            onbellek = xslt_cache.get((anahtar, motor))
            if isinstance(onbellek, Exception):
                raise onbellek
            if onbellek is None:
                try:
                    if motor == "lxml":
                        onbellek = etree.XSLT(
                            etree.XML(xslt_bytes, parser=etree.XMLParser(recover=True)),
                            access_control=etree.XSLTAccessControl(read_network=False),
                        )
                    else:
                        if isinstance(saxon_proc, LazySaxon):
                            saxon_proc, xslt_proc = saxon_proc.get()
                        onbellek = xslt_proc.compile_stylesheet(
                            stylesheet_text=xslt_bytes.decode("utf-8")
                        )
                except Exception as ce:
                    xslt_cache[(anahtar, motor)] = ce
                    raise
                xslt_cache[(anahtar, motor)] = onbellek

            if motor == "lxml":
                return str(onbellek(etree.ElementTree(root)))
            if isinstance(saxon_proc, LazySaxon):
                saxon_proc, xslt_proc = saxon_proc.get()
            src_node = saxon_proc.parse_xml(xml_text=etree.tostring(root, encoding="unicode"))
            return str(onbellek.transform_to_string(xdm_node=src_node))
        except Exception as exc:
            hatalar.append(f"[{motor}] {kisa_hata(exc, 200)}")

    raise RuntimeError(f"XSLT v{surum} her iki motorla da dönüştürülemedi: " + " | ".join(hatalar))
