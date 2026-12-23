"""Tesseract tabanlı yazı tanıma (PyMuPDF içindeki motor + tessdata dil dosyaları)."""
from __future__ import annotations

import os
import threading

import pymupdf as fitz

from ..core import ToolError
from ..paths import tessdata_dir
from ..utils import get_font

LANG_CHOICES = [("tur+eng", "Türkçe + İngilizce"), ("tur", "Türkçe"), ("eng", "İngilizce")]


def available() -> bool:
    return tessdata_dir() is not None


def _lang(lang: str) -> tuple[str, str]:
    td = tessdata_dir()
    if td is None:
        raise ToolError("OCR dil dosyaları bulunamadı. Program klasöründeki 'tessdata' klasörünü kontrol edin.")
    have = {p.stem for p in td.glob("*.traineddata")}
    parts = [p for p in lang.split("+") if p in have]
    if not parts:
        raise ToolError(f"OCR dil dosyası eksik: {lang}. Mevcut diller: {', '.join(sorted(have))}")
    return "+".join(parts), str(td)


_cwd_lock = threading.Lock()


def _short_path(path: str) -> str | None:
    """Klasörün Windows kısa (8.3) yolu; yalnızca harfleri ASCII ise döner (her diskte üretilmez)."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(2048)
        n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, len(buf))
    except Exception:
        return None
    short = buf.value if 0 < n < len(buf) else ""
    return short if short and short.isascii() and os.path.isdir(short) else None


def tess_dir(td: str) -> tuple[str, str | None]:
    """Tesseract'a verilecek dil klasörü → (klasör, önce içine geçilecek klasör ya da None).

    Tesseract dil dosyasını Windows'un eski (ANSI) dosya işleviyle açar; PyMuPDF ise yolu UTF-8 gönderir.
    Bu yüzden yolunda Türkçe harf (ç, ı, ş…) olan klasördeki dil dosyaları bulunamaz ("language initialisation
    failed"). Çözüm: önce kısa yol; kısa ad üretmeyen disklerde (ör. D:, exFAT, ağ) klasöre geçip "." vermek.
    """
    if td.isascii():
        return td, None
    short = _short_path(td)
    if short:
        return short, None
    return ".", td


def textpage(page: fitz.Page, lang: str = "tur+eng", dpi: int = 300):
    language, td = _lang(lang)
    arg, cd = tess_dir(td)
    if cd is None:
        return page.get_textpage_ocr(language=language, dpi=dpi, full=True, tessdata=arg)
    with _cwd_lock:  # çalışma klasörü süreç genelidir: aynı anda tek OCR çağrısı değiştirir, sonra geri alır
        try:
            old = os.getcwd()
        except OSError:
            old = None
        os.chdir(cd)
        try:
            return page.get_textpage_ocr(language=language, dpi=dpi, full=True, tessdata=arg)
        finally:
            if old:
                try:
                    os.chdir(old)
                except OSError:
                    pass


def page_text(page: fitz.Page, lang: str = "tur+eng", dpi: int = 300) -> str:
    tp = textpage(page, lang, dpi)
    return page.get_text("text", textpage=tp, sort=True)


def page_blocks(page: fitz.Page, lang: str = "tur+eng", dpi: int = 300) -> list[str]:
    tp = textpage(page, lang, dpi)
    blocks = page.get_text("blocks", textpage=tp, sort=True)
    return [b[4].strip() for b in blocks if b[6] == 0 and b[4].strip()]


def add_text_layer(page: fitz.Page, lang: str = "tur+eng", dpi: int = 300) -> int:
    """Sayfanın görüntüsünü bozmadan üzerine görünmez, seçilebilir/aranabilir yazı katmanı ekler."""
    tp = textpage(page, lang, dpi)
    words = page.get_text("words", textpage=tp)
    if not words:
        return 0
    font = get_font("arial")
    tw = fitz.TextWriter(page.rect)
    rot = page.rotation_matrix
    count = 0
    for w in words:
        text = w[4]
        r = fitz.Rect(w[:4]) * rot  # görünen koordinat
        if r.is_empty or not text.strip():
            continue
        unit = font.text_length(text, fontsize=1)
        if unit <= 0:
            continue
        size = r.width / unit
        size = max(r.height * 0.5, min(size, r.height * 1.6))
        try:
            tw.append(fitz.Point(r.x0, r.y1 - r.height * 0.18), text, font=font, fontsize=size)
            count += 1
        except Exception:
            continue
    if count:
        tw.write_text(page, render_mode=3, matrix=page.derotation_matrix)
    return count
