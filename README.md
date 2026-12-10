# ubl-fatura-pdf

GİB UBL-TR **e-Fatura** ve **e-Arşiv** XML dosyalarını (düz `.xml`, `.zip` ve iç-içe `.zip`) tamamen **çevrimdışı** işleyip:

1. Düzenli klasör ağacına (`EFATURA|EARSIV / GELEN|GIDEN / YYYY / AA`) kopyalar,
2. Belgeye gömülü XSLT şablonundan **PDF** üretir (`lxml` XSLT 1.0 + `saxonche` XSLT 2.0/3.0 çift motorlu fallback + Chromium/Playwright),
3. **Özet CSV** (`Fatura_Ozet_Raporu_<RUN_ID>.csv`) ve hata varsa **Hata Listesi CSV** (`Hata_Listesi_<RUN_ID>.csv`) oluşturur.

---

## Kurulum

### Ön Koşul: `uv` ve Playwright Chromium

#### Linux (CachyOS / Arch)
```bash
# uv kurulumu (yoksa)
sudo pacman -S uv

# Aracı global CLI olarak kur
uv tool install git+https://github.com/taragay-mk/ubl-fatura-pdf.git

# Chromium tarayıcısını tek seferlik kur
uvx playwright install chromium
```

#### Windows 11 (PowerShell)
```powershell
# uv kurulumu (yoksa)
winget install --id=astral-sh.uv -e

# Aracı global CLI olarak kur
uv tool install git+https://github.com/taragay-mk/ubl-fatura-pdf.git

# Chromium tarayıcısını tek seferlik kur
uvx playwright install chromium
```

---

## Kullanım

İşlenecek `.zip` ve/veya `.xml` dosyalarının bulunduğu klasöre geçip çalıştırın:

```bash
# Doğrudan VKN vererek (otomatik / beklemesiz)
ubl-fatura-pdf --vkn 1234567890

# Farklı giriş/çıkış klasörü ve işçi sayısı ile
ubl-fatura-pdf --vkn 1234567890 --input-dir ./gelen_zipler --output-dir ./arsiv --workers 4

# Etkileşimli mod (VKN sorar veya yerel portfoy.json menüsünü açar)
ubl-fatura-pdf
```

> **Not:** GELEN / GİDEN yönü verilen `--vkn` (veya `UBL_FATURA_VKN` ortam değişkeni) değerine göre belirlenir.

### Opsiyonel Yerel Mükellef Menüsü (`portfoy.json`)
Sık çalıştığınız mükellefleri tek tuşla seçmek için yerel bir `portfoy.json` oluşturabilirsiniz (bu dosya repoya dahil edilmez):
- **Linux:** `~/.config/ubl-fatura-pdf/portfoy.json`
- **Windows:** `%APPDATA%\ubl-fatura-pdf\portfoy.json`

```json
{
  "1": ["1234567890", "ORNEK FIRMA A.S."],
  "2": ["0987654321", "DENEME LTD. STI."]
}
```

---

## Çıktılar

### Klasör Ağacı
```text
EFATURA|EARSIV / GELEN|GIDEN / YYYY / AA / [ÖNEK_]YYYYAAGG_FaturaNo_KarşıVKN_Unvan.(xml|pdf)
```
Önekler: `IADE_`, `TEVKIFAT_`, `RED_` (uygulama yanıtı reddi).

### Rapor Dosyaları
Aynı klasörde birden fazla çalıştırmada dosyaların birbirini ezmemesi için `RUN_ID` (`YYYYMMDD_HHMMSS_PID`) eklenir:

| Dosya | İçerik |
|---|---|
| `Fatura_Ozet_Raporu_<RUN_ID>.csv` | UTF-8 BOM, `;` ayraçlı özet tablo. Fatura No ve VKN başına Excel uyumu için `'` konur. |
| `Hata_Listesi_<RUN_ID>.csv` | Yalnızca hata varsa oluşur (`Kaynak Dosya`, `Aşama`: `XML`/`PDF`/`GENEL`, `Hata Mesajı`). |
| `islem_log_<RUN_ID>.log` | Çalıştırma logu. |

**PDF Durumu Değerleri:** `OK` (üretildi) · `XSLT_YOK` (belgede şablon yok, hata sayılmaz) · `HATA` (şablon vardı ama üretilemedi).

---

## Çalışma Sonrası Kontrol Listesi

Konsolun sonundaki **XML / PDF SAYI KARŞILAŞTIRMASI** panelini kontrol edin:
- [ ] **Bulunan Toplam XML = İşlenen (Satır Oluşan)** (Fark varsa `Hata_Listesi` dosyasını inceleyin).
- [ ] **PDF Üretilen + Şablon Yok = İşlenen** (`PDF Üretim Hatası = 0`).
- [ ] `UYARI` satırı çıkmadıysa sayılar tutarlıdır.
- [ ] Rastgele 2–3 PDF açıp unvan, tutar, KDV ve Türkçe karakterleri doğrulayın.

## Hata Giderme

| Belirti | Olası Sebep | Çözüm |
|---|---|---|
| Hiç PDF çıkmıyor / Playwright hatası | Chromium kurulu değil | `uvx playwright install chromium` |
| `PDF Üretim Hatası` > 0 | XSLT şablonu iki motorla da işlenemedi | `Hata_Listesi` içindeki `[lxml]` / `[saxon]` hata detayını inceleyin. |
| `Hiç İşlenemeyen XML` > 0 | Bozuk veya eksik XML | Dosyayı kaynaktan yeniden indirin. |
| Yanlış GELEN/GIDEN klasörü | Yanlış `--vkn` seçimi | Doğru mükellef VKN'si ile tekrar çalıştırın. |

---

## Geliştirme & Yerel Kontroller

```bash
uv sync --dev
uv run ruff check src tests
uv run ruff format --check src tests
uv run pytest -v
```

## Lisans

MIT
