"""Opsiyonel yerel mükellef portföyü yapılandırması."""

from __future__ import annotations

import json
import os
from pathlib import Path


def default_config_path() -> Path:
    """Platforma göre varsayılan portfoy.json yolunu döndürür."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "ubl-fatura-pdf" / "portfoy.json"


def load_portfoy(path: Path | None = None) -> dict[str, tuple[str, str]]:
    """Yerel portfoy.json dosyasını okur. Dosya yoksa boş sözlük döner.

    Beklenen JSON formatı:
    {
      "1": ["1234567890", "ÖRNEK FİRMA A.Ş."],
      "2": ["0987654321", "DENEME LTD. ŞTİ."]
    }
    """
    target = path or default_config_path()
    if not target.is_file():
        return {}
    raw = json.loads(target.read_text(encoding="utf-8"))
    portfoy: dict[str, tuple[str, str]] = {}
    for key, value in raw.items():
        if isinstance(value, list) and len(value) == 2:
            portfoy[str(key)] = (str(value[0]).strip(), str(value[1]).strip())
    return portfoy
