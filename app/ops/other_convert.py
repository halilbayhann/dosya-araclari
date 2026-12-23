"""13-16: Resim biçimi dönüştürme, Office biçimleri arası dönüştürme, OCR."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PIL import Image, features

from .. import office
from ..core import Option, Tool, ToolError, register
from ..utils import (EXCEL_EXTS, IMAGE_EXTS, PDF_EXTS, PPT_EXTS, RASTER_SAVE_EXTS, WORD_EXTS, image_frames,
                     load_image, open_pdf, parse_pages, save_image)
from . import ocr

# ------------------------------------------------------------------ 13 Resim biçimi
FORMAT_CHOICES = [("JPEG", "JPG"), ("PNG", "PNG"), ("WEBP", "WEBP"), ("HEIF", "HEIC"), ("BMP", "BMP"),
                  ("TIFF", "TIFF"), ("GIF", "GIF"), ("ICO", "ICO (simge)")]
if features.check("avif"):
    FORMAT_CHOICES.insert(4, ("AVIF", "AVIF"))


def run_image_convert(job, src: Path):
    fmt = job["format"]
    ext = RASTER_SAVE_EXTS[fmt]
    frames = image_frames(src) if fmt != "GIF" else [load_image(src)]
    exif = None
    icc = None
    if job["keep_meta"]:
        try:
            with Image.open(src) as probe:
                ex = probe.getexif()
                if ex:
                    ex[0x0112] = 1  # yön bilgisi resme uygulandı
                    exif = ex.tobytes()
                icc = probe.info.get("icc_profile")
        except Exception:
            pass
    outs = []
    for i, img in enumerate(frames):
        name = src.stem if len(frames) == 1 else f"{src.stem}_{i + 1}"
        dst = job.out(src, "", ext, name=name)
        save_image(img, dst, fmt, quality=int(job["quality"]), exif=exif, icc=icc, bg=job["background"])
        outs.append(dst)
    return outs


register(Tool(
    "image_convert", "Resim Biçimi Dönüştür", "convert",
    "JPG, PNG, WEBP, HEIC, BMP, TIFF, GIF ve ICO biçimleri arasında dönüştürür.", "🔁",
    IMAGE_EXTS + (".svg",), run_image_convert, [
        Option("format", "Hedef biçim", "choice", "JPEG", FORMAT_CHOICES),
        Option("quality", "Kalite", "int", 92, minimum=10, maximum=100, suffix=" %",
               show_if={"format": ("JPEG", "WEBP", "AVIF", "HEIF")}),
        Option("background", "Şeffaf alanların rengi", "color", "#FFFFFF",
               show_if={"format": ("JPEG", "BMP")}),
        Option("keep_meta", "Çekim bilgilerini (EXIF) ve renk profilini koru", "bool", True),
    ], keywords="heic jpg png webp ico bmp tiff gif svg dönüştür", number=13))


# ------------------------------------------------------------------ 14 Office biçimleri
TARGETS = {
    "modern": {"word": (16, ".docx"), "excel": (51, ".xlsx"), "powerpoint": (24, ".pptx")},
    "legacy": {"word": (0, ".doc"), "excel": (56, ".xls"), "powerpoint": (1, ".ppt")},
    "odf": {"word": (23, ".odt"), "excel": (60, ".ods"), "powerpoint": (35, ".odp")},
    "rtf": {"word": (6, ".rtf")},
    "csv": {"excel": (62, ".csv")},
}


def office_kind(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in WORD_EXTS:
        return "word"
    if ext in EXCEL_EXTS:
        return "excel"
    if ext in PPT_EXTS:
        return "powerpoint"
    return None


def run_office_convert(job, src: Path):
    kind = office_kind(src)
    target = TARGETS[job["target"]].get(kind)
    if not target:
        raise ToolError("Bu dosya türü seçilen hedef biçime çevrilemez.")
    fmt, ext = target
    if src.suffix.lower() == ext:
        raise ToolError(f"Dosya zaten {ext} biçiminde.")
    dst = job.out(src, "", ext)
    if kind == "word":
        office.word_save_as(job, src, dst, fmt)
    elif kind == "excel":
        dst = office.excel_save_as(job, src, dst, fmt)
    else:
        dst = office.ppt_save_as(job, src, dst, fmt)
    return [dst]


register(Tool(
    "office_convert", "Office Biçimi Dönüştür", "convert",
    "Eski Office dosyalarını yeni biçime (doc→docx, xls→xlsx, ppt→pptx) ya da OpenDocument'e çevirir.", "🗂️",
    WORD_EXTS + EXCEL_EXTS + PPT_EXTS, run_office_convert, [
        Option("target", "Hedef", "choice", "modern", [
            ("modern", "Yeni Office (docx, xlsx, pptx)"),
            ("legacy", "Eski Office 97-2003 (doc, xls, ppt)"),
            ("odf", "OpenDocument / LibreOffice (odt, ods, odp)"),
            ("rtf", "Zengin metin RTF (yalnızca Word)"),
            ("csv", "CSV (yalnızca Excel, etkin sayfa)"),
        ]),
    ], needs=("office",), keywords="doc docx xls xlsx ppt pptx odt eski yeni", number=14))


# ------------------------------------------------------------------ 15 OCR: aranabilir PDF
def run_ocr_pdf(job, src: Path):
    if src.suffix.lower() in PDF_EXTS:
        doc = open_pdf(src)
    else:
        doc = fitz.open()
        for img in image_frames(src):
            from ..utils import image_to_bytes
            data = image_to_bytes(img.convert("RGB") if img.mode not in ("RGB", "L") else img, "JPEG", 92)
            dpi = img.info.get("dpi", (300, 300))[0] or 300
            w, h = img.width * 72 / dpi, img.height * 72 / dpi
            page = doc.new_page(width=w, height=h)
            page.insert_image(page.rect, stream=data)
    pages = parse_pages(job["pages"], doc.page_count)
    done = skipped = words = 0
    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}/{doc.page_count} okunuyor")
        page = doc[pno]
        if job["skip_text"] and len(page.get_text("text").strip()) > 20:
            skipped += 1
            continue
        words += ocr.add_text_layer(page, job["lang"], int(job["dpi"]))
        done += 1
    dst = job.out(src, "_ocr", ".pdf")
    doc.subset_fonts()
    doc.save(str(dst), garbage=3, deflate=True)
    doc.close()
    job.log(f"   {done} sayfa okundu, {words} kelime tanındı" + (f", {skipped} sayfada zaten yazı vardı" if skipped else "") + ".")
    return [dst]


register(Tool(
    "ocr_pdf", "OCR: Aranabilir PDF", "convert",
    "Taranmış PDF'leri ve resimleri, yazısı seçilip kopyalanabilen ve aranabilen PDF'ye çevirir.", "🔎",
    PDF_EXTS + IMAGE_EXTS, run_ocr_pdf, [
        Option("lang", "Belge dili", "choice", "tur+eng", ocr.LANG_CHOICES),
        Option("dpi", "Okuma çözünürlüğü", "choice", 300,
               [(200, "200 DPI (hızlı)"), (300, "300 DPI (önerilen)"), (400, "400 DPI (küçük yazılar)")]),
        Option("skip_text", "Zaten yazı içeren sayfaları atla", "bool", True),
        Option("pages", "Sayfalar", "pages", "", placeholder="Boş = tümü"),
    ], needs=("ocr",), keywords="ocr tarama taranmış aranabilir metin tanıma", number=15))


# ------------------------------------------------------------------ 16 OCR: metne çevir
def run_ocr_text(job, src: Path):
    blocks_by_page: list[list[str]] = []
    if src.suffix.lower() in PDF_EXTS:
        doc = open_pdf(src)
        pages = parse_pages(job["pages"], doc.page_count)
        for i, pno in enumerate(pages):
            job.progress(i / len(pages), f"Sayfa {pno + 1} okunuyor")
            blocks_by_page.append(ocr.page_blocks(doc[pno], job["lang"], int(job["dpi"])))
        doc.close()
    else:
        frames = image_frames(src)
        for i, img in enumerate(frames):
            job.progress(i / len(frames), f"Resim {i + 1} okunuyor")
            from ..utils import image_to_bytes
            tmpdoc = fitz.open()
            dpi = img.info.get("dpi", (300, 300))[0] or 300
            page = tmpdoc.new_page(width=img.width * 72 / dpi, height=img.height * 72 / dpi)
            page.insert_image(page.rect, stream=image_to_bytes(img.convert("RGB"), "PNG"))
            blocks_by_page.append(ocr.page_blocks(page, job["lang"], int(job["dpi"])))
            tmpdoc.close()
    total = sum(len(b) for b in blocks_by_page)
    if not total:
        raise ToolError("Hiç yazı tanınamadı. Görüntü çok bulanık ya da dil seçimi yanlış olabilir.")
    if job["output"] == "docx":
        from docx import Document
        from docx.shared import Pt
        d = Document()
        style = d.styles["Normal"]
        style.font.name = "Calibri"
        style.font.size = Pt(11)
        for pi, blocks in enumerate(blocks_by_page):
            if pi:
                d.add_page_break()
            for b in blocks:
                d.add_paragraph(" ".join(b.split("\n")) if job["join_lines"] else b)
        dst = job.out(src, "_metin", ".docx")
        d.save(str(dst))
    else:
        parts = []
        for pi, blocks in enumerate(blocks_by_page):
            if len(blocks_by_page) > 1:
                parts.append(f"===== Sayfa {pi + 1} =====")
            for b in blocks:
                parts.append((" ".join(b.split("\n")) if job["join_lines"] else b) + "\n")
        dst = job.out(src, "_metin", ".txt")
        dst.write_text("\n".join(parts), encoding="utf-8-sig")
    return [dst]


register(Tool(
    "ocr_text", "OCR: Resimden Yazıya", "convert",
    "Fotoğraf, ekran görüntüsü ya da taranmış PDF'teki yazıyı düzenlenebilir Word ya da TXT dosyasına çıkarır.", "👁️",
    PDF_EXTS + IMAGE_EXTS, run_ocr_text, [
        Option("output", "Çıktı", "choice", "docx", [("docx", "Word belgesi (DOCX)"), ("txt", "Düz metin (TXT)")]),
        Option("lang", "Dil", "choice", "tur+eng", ocr.LANG_CHOICES),
        Option("dpi", "Okuma çözünürlüğü (PDF için)", "choice", 300,
               [(200, "200 DPI (hızlı)"), (300, "300 DPI (önerilen)"), (400, "400 DPI (küçük yazılar)")]),
        Option("join_lines", "Paragraf içindeki satırları birleştir", "bool", True),
        Option("pages", "Sayfalar (PDF için)", "pages", "", placeholder="Boş = tümü"),
    ], needs=("ocr",), keywords="ocr yazı tanıma fotoğraftan metin", number=16))
