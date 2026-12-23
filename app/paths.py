"""Uygulama, veri ve yardımcı dosya konumları."""
import os
import sys
from pathlib import Path

from . import APP_ID


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home())
    d = base / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def signatures_dir() -> Path:
    d = data_dir() / "imzalar"
    d.mkdir(parents=True, exist_ok=True)
    return d


def tessdata_dir() -> Path | None:
    candidates = [app_dir() / "tessdata", data_dir() / "tessdata"]
    if os.environ.get("TESSDATA_PREFIX"):
        candidates.append(Path(os.environ["TESSDATA_PREFIX"]))
    for var in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.environ.get(var):
            candidates.append(Path(os.environ[var]) / "Tesseract-OCR" / "tessdata")
    if os.environ.get("LOCALAPPDATA"):
        candidates.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Tesseract-OCR" / "tessdata")
    for c in candidates:
        if c.is_dir() and any(c.glob("*.traineddata")):
            return c
    return None


FONTS_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

FONT_FILES = {
    "arial": "arial.ttf",
    "arial_bold": "arialbd.ttf",
    "segoe": "segoeui.ttf",
    "segoe_bold": "segoeuib.ttf",
    "times": "times.ttf",
    "courier": "cour.ttf",
    "consolas": "consola.ttf",
    "calibri": "calibri.ttf",
    "script": "segoesc.ttf",
    "georgia": "georgia.ttf",
}

FONT_CHOICES = [
    ("arial", "Arial"),
    ("arial_bold", "Arial Kalın"),
    ("segoe", "Segoe UI"),
    ("calibri", "Calibri"),
    ("times", "Times New Roman"),
    ("georgia", "Georgia"),
    ("courier", "Courier New"),
    ("consolas", "Consolas"),
    ("script", "Segoe Script (el yazısı)"),
]


# PDF düzenleyici için yazı tipi aileleri: anahtar → (görünen ad, Qt aile adı, (normal, kalın, italik, kalın italik))
FONT_FAMILIES = {
    "arial": ("Arial", "Arial", ("arial.ttf", "arialbd.ttf", "ariali.ttf", "arialbi.ttf")),
    "times": ("Times New Roman", "Times New Roman", ("times.ttf", "timesbd.ttf", "timesi.ttf", "timesbi.ttf")),
    "calibri": ("Calibri", "Calibri", ("calibri.ttf", "calibrib.ttf", "calibrii.ttf", "calibriz.ttf")),
    "segoe": ("Segoe UI", "Segoe UI", ("segoeui.ttf", "segoeuib.ttf", "segoeuii.ttf", "segoeuiz.ttf")),
    "tahoma": ("Tahoma", "Tahoma", ("tahoma.ttf", "tahomabd.ttf", "tahoma.ttf", "tahomabd.ttf")),
    "verdana": ("Verdana", "Verdana", ("verdana.ttf", "verdanab.ttf", "verdanai.ttf", "verdanaz.ttf")),
    "georgia": ("Georgia", "Georgia", ("georgia.ttf", "georgiab.ttf", "georgiai.ttf", "georgiaz.ttf")),
    "courier": ("Courier New", "Courier New", ("cour.ttf", "courbd.ttf", "couri.ttf", "courbi.ttf")),
    "consolas": ("Consolas", "Consolas", ("consola.ttf", "consolab.ttf", "consolai.ttf", "consolaz.ttf")),
    "script": ("Segoe Script (el yazısı)", "Segoe Script", ("segoesc.ttf", "segoescb.ttf", "segoesc.ttf", "segoescb.ttf")),
}
_OLD_FONT_KEYS = {"arial_bold": ("arial", True), "segoe_bold": ("segoe", True)}


def split_font_key(key: str) -> tuple[str, bool]:
    """Eski tek parça anahtarı (ör. 'arial_bold') aile + kalın bilgisine çevirir."""
    if key in _OLD_FONT_KEYS:
        return _OLD_FONT_KEYS[key]
    return (key if key in FONT_FAMILIES else "arial"), False


def font_variant(family: str = "arial", bold: bool = False, italic: bool = False) -> str:
    """Ailenin istenen biçiminin TTF yolunu döndürür; yoksa normaline, o da yoksa Arial'e düşer."""
    files = FONT_FAMILIES.get(family, FONT_FAMILIES["arial"])[2]
    for name in (files[(1 if bold else 0) + (2 if italic else 0)], files[1 if bold else 0], files[0]):
        p = FONTS_DIR / name
        if p.exists():
            return str(p)
    return font_file("arial")


def match_family(pdf_font: str, flags: int = 0) -> tuple[str, bool, bool]:
    """PDF'teki yazı tipi adına en yakın Windows ailesini bulur: (aile, kalın, italik)."""
    n = (pdf_font or "").lower().replace(" ", "").replace("-", "").replace("_", "")
    if "+" in n:
        n = n.split("+", 1)[1]
    bold = bool(flags & 16) or any(k in n for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = bool(flags & 2) or any(k in n for k in ("italic", "oblique"))
    table = (("calibri", "calibri"), ("carlito", "calibri"), ("timesnew", "times"), ("times", "times"),
             ("tinos", "times"), ("liberationserif", "times"), ("cambria", "times"), ("garamond", "times"),
             ("bookantiqua", "times"), ("palatino", "times"), ("georgia", "georgia"),
             ("couriernew", "courier"), ("courier", "courier"), ("cousine", "courier"),
             ("liberationmono", "courier"), ("consolas", "consolas"), ("segoeui", "segoe"), ("segoe", "segoe"),
             ("tahoma", "tahoma"), ("verdana", "verdana"), ("dejavusans", "verdana"), ("arial", "arial"),
             ("helvetica", "arial"), ("arimo", "arial"), ("liberationsans", "arial"), ("roboto", "arial"),
             ("opensans", "arial"))
    for key, fam in table:
        if key in n:
            return fam, bold, italic
    if flags & 8:
        return "courier", bold, italic
    if flags & 4:
        return "times", bold, italic
    return "arial", bold, italic


def font_file(key: str = "arial") -> str:
    """Türkçe karakterleri destekleyen bir TTF yolu döndürür."""
    p = FONTS_DIR / FONT_FILES.get(key, "arial.ttf")
    if p.exists():
        return str(p)
    for fallback in ("arial.ttf", "segoeui.ttf", "tahoma.ttf", "verdana.ttf"):
        fp = FONTS_DIR / fallback
        if fp.exists():
            return str(fp)
    raise FileNotFoundError("Windows yazı tipi bulunamadı (arial.ttf).")
