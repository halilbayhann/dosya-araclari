"""7-12: PDF'yi Word, Excel, PowerPoint, resim ve metne dönüştürme; resimleri çıkarma."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import pymupdf as fitz

from ..core import Option, Tool, ToolError, register
from ..utils import PDF_EXTS, open_pdf, parse_pages, pixmap_to_image, save_image
from . import ocr

PAGES = Option("pages", "Sayfalar", "pages", "", placeholder="Boş = tümü · ör: 1-3, 5, 8-son")


# ------------------------------------------------------------------ 7 PDF → Word
def run_pdf_word(job, src: Path):
    dst = job.out(src, "", ".docx")
    from pdf2docx import Converter
    logging.getLogger().setLevel(logging.ERROR)
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    doc.close()
    cv = Converter(str(src))
    try:
        cv.convert(str(dst), pages=pages, multi_processing=False)
    finally:
        cv.close()
    return [dst]


register(Tool(
    "pdf_to_word", "PDF → Word", "from_pdf", "PDF'yi düzenlenebilir Word (DOCX) belgesine çevirir.", "📘",
    PDF_EXTS, run_pdf_word, [
        Option("pages", "Sayfalar", "pages", "", placeholder="Boş = tümü · ör: 1-3, 5"),
    ], keywords="docx word düzenlenebilir", number=7,
    note="Not: Taranmış (resim) PDF'lerde önce 'OCR: Aranabilir PDF' aracını kullanın."))


# ------------------------------------------------------------------ 8 PDF → Excel
_NUM_TR = re.compile(r"^[-+]?\d{1,3}(\.\d{3})+(,\d+)?$|^[-+]?\d+,\d+$")
_NUM_EN = re.compile(r"^[-+]?\d{1,3}(,\d{3})+(\.\d+)?$|^[-+]?\d+\.\d+$|^[-+]?\d+$")


def to_number(text):
    if text is None:
        return None
    s = str(text).strip().replace(" ", "").replace(" ", "")
    pct = s.endswith("%")
    s = s.rstrip("%").lstrip("₺$€").rstrip("₺$€TLtl")
    if not s or len(s) > 20:
        return text
    try:
        if _NUM_TR.match(s):
            v = float(s.replace(".", "").replace(",", "."))
        elif _NUM_EN.match(s):
            if re.fullmatch(r"[-+]?0\d+", s):
                return text  # baştaki sıfırlar (ör. sicil no) korunur
            v = float(s.replace(",", "")) if ("," in s or "." in s) else int(s)
        else:
            return text
    except ValueError:
        return text
    return v / 100 if pct else v


def _clean(cell):
    if cell is None:
        return ""
    return str(cell).replace("\r", "").replace("­", "-").strip()


def run_pdf_excel(job, src: Path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="BBBBBB")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="E8EEF8")
    single = None
    if job["layout"] == "single":
        single = wb.create_sheet("Tablolar")
    table_count = 0

    def write_rows(ws, rows, start_row, header=True):
        r = start_row
        for ri, row in enumerate(rows):
            for ci, val in enumerate(row, start=1):
                v = _clean(val)
                if job["numbers"]:
                    v = to_number(v)
                c = ws.cell(row=r, column=ci, value=v if v != "" else None)
                c.border = border
                c.alignment = Alignment(vertical="top", wrap_text=isinstance(v, str) and "\n" in v)
                if header and ri == 0:
                    c.font = Font(bold=True)
                    c.fill = head_fill
            r += 1
        return r

    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}")
        page = doc[pno]
        strategies = {"auto": ["lines", "text"], "lines": ["lines"], "text": ["text"]}[job["strategy"]]
        tables = []
        for strat in strategies:
            try:
                found = page.find_tables(strategy=strat)
                tables = [t for t in found.tables if t.row_count >= 1 and t.col_count >= 2]
            except Exception:
                tables = []
            if tables:
                break
        if job["layout"] == "page":
            ws = wb.create_sheet(f"Sayfa {pno + 1}")
            row = 1
        for ti, t in enumerate(tables):
            rows = t.extract()
            table_count += 1
            if job["layout"] == "table":
                ws = wb.create_sheet(f"S{pno + 1} Tablo {ti + 1}"[:31])
                row = 1
            elif job["layout"] == "single":
                ws = single
                row = ws.max_row + (2 if ws.max_row > 1 else 0)
                ws.cell(row=row, column=1, value=f"Sayfa {pno + 1} · Tablo {ti + 1}").font = Font(bold=True, color="2B7DE9")
                row += 1
            else:
                if row > 1:
                    row += 1
            row = write_rows(ws, rows, row)
        if not tables and job["text_fallback"]:
            lines = [ln.replace("­", "-") for ln in page.get_text("text", sort=True).splitlines() if ln.strip()]
            if lines:
                if job["layout"] == "page":
                    target = ws
                elif job["layout"] == "single":
                    target = single
                else:
                    target = wb.create_sheet(f"S{pno + 1} Metin"[:31])
                r = target.max_row + (2 if target.max_row > 1 else 0)
                for ln in lines:
                    parts = re.split(r"\s{2,}|\t", ln.strip())
                    for ci, p in enumerate(parts, start=1):
                        target.cell(row=r, column=ci, value=to_number(p) if job["numbers"] else p)
                    r += 1
    doc.close()
    if not wb.worksheets:
        raise ToolError("PDF'te tablo bulunamadı. 'Tablo bulunamazsa metni aktar' seçeneğini açabilirsiniz.")
    for ws in wb.worksheets:
        widths: dict[int, int] = {}
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:
                    ln = max(len(s) for s in str(c.value).split("\n"))
                    widths[c.column] = max(widths.get(c.column, 0), ln)
        for col, w in widths.items():
            ws.column_dimensions[get_column_letter(col)].width = min(60, max(8, w + 2))
    dst = job.out(src, "", ".xlsx")
    wb.save(str(dst))
    job.log(f"   {table_count} tablo bulundu.")
    return [dst]


register(Tool(
    "pdf_to_excel", "PDF → Excel", "from_pdf", "PDF'teki tabloları bulup Excel'e aktarır; sayıları sayıya çevirir.",
    "📗", PDF_EXTS, run_pdf_excel, [
        Option("strategy", "Tablo algılama", "choice", "auto", [
            ("auto", "Otomatik"), ("lines", "Çizgili tablolar"), ("text", "Çizgisiz tablolar (hizalamaya göre)")]),
        Option("layout", "Excel düzeni", "choice", "page", [
            ("page", "Her PDF sayfası ayrı çalışma sayfası"), ("table", "Her tablo ayrı çalışma sayfası"),
            ("single", "Hepsi tek çalışma sayfasında")]),
        Option("numbers", "Sayıları sayı olarak aktar (1.234,56 → 1234,56)", "bool", True),
        Option("text_fallback", "Tablo bulunamayan sayfalarda metni satır satır aktar", "bool", True),
        PAGES,
    ], keywords="xlsx tablo excel", number=8))


# ------------------------------------------------------------------ 9 PDF → PowerPoint
def run_pdf_ppt(job, src: Path):
    from pptx import Presentation
    from pptx.util import Emu
    import io

    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    first = doc[pages[0]].rect
    prs = Presentation()
    emu_per_pt = 12700
    prs.slide_width = Emu(int(first.width * emu_per_pt))
    prs.slide_height = Emu(int(first.height * emu_per_pt))
    blank = prs.slide_layouts[6]
    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}")
        page = doc[pno]
        pix = page.get_pixmap(dpi=int(job["dpi"]), alpha=False)
        img = pixmap_to_image(pix)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=90, optimize=True) if job["dpi"] < 250 else img.save(buf, "PNG")
        buf.seek(0)
        slide = prs.slides.add_slide(blank)
        sw, sh = prs.slide_width, prs.slide_height
        ratio = min(sw / page.rect.width, sh / page.rect.height)
        w, h = int(page.rect.width * ratio), int(page.rect.height * ratio)
        slide.shapes.add_picture(buf, int((sw - w) / 2), int((sh - h) / 2), w, h)
        if job["notes"]:
            text = page.get_text("text", sort=True).strip()
            if text:
                slide.notes_slide.notes_text_frame.text = text
    doc.close()
    dst = job.out(src, "", ".pptx")
    prs.save(str(dst))
    return [dst]


register(Tool(
    "pdf_to_ppt", "PDF → PowerPoint", "from_pdf", "Her PDF sayfasını yüksek kaliteli bir slayta dönüştürür.", "📙",
    PDF_EXTS, run_pdf_ppt, [
        Option("dpi", "Slayt kalitesi", "choice", 200, [(150, "Standart"), (200, "Yüksek"), (300, "Çok yüksek")]),
        Option("notes", "Sayfadaki metni konuşmacı notlarına ekle (kopyalanabilir)", "bool", True),
        PAGES,
    ], keywords="pptx sunum slayt", number=9))


# ------------------------------------------------------------------ 10 PDF → Resim
def run_pdf_img(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    fmt = job["format"]
    ext = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "TIFF": ".tif"}[fmt]
    folder = job.out_folder(src, "_resimler") if len(pages) > 1 else None
    outs = []
    dpi = int(job["dpi"])
    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}")
        page = doc[pno]
        pix = page.get_pixmap(dpi=dpi, alpha=job["transparent"] and fmt in ("PNG", "WEBP"),
                              colorspace=fitz.csGRAY if job["gray"] else fitz.csRGB)
        img = pixmap_to_image(pix)
        name = f"{src.stem}_sayfa-{pno + 1:0{len(str(doc.page_count))}d}"
        dst = job.out(src, "", ext, name=name, folder=folder)
        save_image(img, dst, fmt, quality=int(job["quality"]), dpi=(dpi, dpi))
        outs.append(dst)
    doc.close()
    if folder:
        job.log(f"   {len(outs)} resim → {folder.name}")
        return [folder]
    return outs


register(Tool(
    "pdf_to_images", "PDF → Resim", "from_pdf", "PDF sayfalarını JPG, PNG, WEBP ya da TIFF resimlerine çevirir.", "🌄",
    PDF_EXTS, run_pdf_img, [
        Option("format", "Resim biçimi", "choice", "JPEG",
               [("JPEG", "JPG"), ("PNG", "PNG"), ("WEBP", "WEBP"), ("TIFF", "TIFF")]),
        Option("dpi", "Çözünürlük", "choice", 150, [
            (72, "72 DPI (ekran, küçük)"), (100, "100 DPI"), (150, "150 DPI (önerilen)"),
            (200, "200 DPI"), (300, "300 DPI (baskı)"), (600, "600 DPI (çok yüksek)")]),
        Option("quality", "JPG/WEBP kalitesi", "int", 90, minimum=30, maximum=100, suffix=" %",
               show_if={"format": ("JPEG", "WEBP")}),
        Option("gray", "Siyah-beyaz (gri tonlamalı)", "bool", False),
        Option("transparent", "Şeffaf arka plan", "bool", False, show_if={"format": ("PNG", "WEBP")}),
        PAGES,
    ], keywords="jpg png görüntü sayfa resim", number=10))


# ------------------------------------------------------------------ 11 PDF → Metin
def run_pdf_txt(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    parts = []
    ocr_used = 0
    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}")
        page = doc[pno]
        text = page.get_text("text", sort=job["order"] == "sorted").replace("­", "-")
        if not text.strip() and job["ocr"]:
            if ocr.available():
                text = ocr.page_text(page, job["lang"])
                ocr_used += 1
        if job["separator"]:
            parts.append(f"===== Sayfa {pno + 1} =====\n{text.strip()}\n")
        else:
            parts.append(text.strip() + "\n")
    doc.close()
    dst = job.out(src, "", ".txt")
    dst.write_text("\n".join(parts), encoding="utf-8-sig")
    if ocr_used:
        job.log(f"   {ocr_used} sayfada OCR kullanıldı.")
    return [dst]


register(Tool(
    "pdf_to_text", "PDF → Metin (TXT)", "from_pdf", "PDF'teki tüm yazıyı düz metin dosyasına aktarır.", "🔤",
    PDF_EXTS, run_pdf_txt, [
        Option("order", "Okuma sırası", "choice", "sorted",
               [("sorted", "Yukarıdan aşağı, soldan sağa"), ("raw", "PDF'teki sıra")]),
        Option("separator", "Sayfa ayraçları ekle", "bool", True),
        Option("ocr", "Yazısı olmayan (taranmış) sayfalarda OCR uygula", "bool", True),
        Option("lang", "OCR dili", "choice", "tur+eng", ocr.LANG_CHOICES, show_if={"ocr": True}),
        PAGES,
    ], keywords="txt metin yazı çıkar", number=11))


# ------------------------------------------------------------------ 12 Resimleri çıkar
def run_extract_images(job, src: Path):
    doc = open_pdf(src)
    seen: set[int] = set()
    folder = None
    count = 0
    min_px = int(job["min_size"])
    pages = parse_pages(job["pages"], doc.page_count)
    for i, pno in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {pno + 1}")
        for img in doc[pno].get_images(full=True):
            xref, smask = img[0], img[1]
            if xref in seen:
                continue
            seen.add(xref)
            if img[2] < min_px or img[3] < min_px:
                continue
            try:
                info = doc.extract_image(xref)
            except Exception:
                continue
            ext = info.get("ext", "png")
            data = info["image"]
            want = job["format"]
            if smask or want != "original" or ext not in ("jpeg", "jpg", "png"):
                try:
                    pix = fitz.Pixmap(doc, xref)
                    if smask:
                        pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
                    if pix.colorspace and pix.colorspace.n not in (1, 3):
                        pix = fitz.Pixmap(fitz.csRGB, pix)
                    pil = pixmap_to_image(pix)
                except Exception:
                    pil = None
                if pil is not None:
                    fmt = "JPEG" if want == "jpg" else "PNG"
                    if want == "original" and ext in ("jpeg", "jpg") and not smask:
                        fmt = "JPEG"
                    if folder is None:
                        folder = job.out_folder(src, "_resimler")
                    count += 1
                    dst = job.out(src, "", ".jpg" if fmt == "JPEG" else ".png",
                                  name=f"s{pno + 1}_resim{count}", folder=folder)
                    save_image(pil, dst, fmt, quality=95)
                    continue
            if folder is None:
                folder = job.out_folder(src, "_resimler")
            count += 1
            dst = job.out(src, "", "." + ("jpg" if ext == "jpeg" else ext), name=f"s{pno + 1}_resim{count}",
                          folder=folder)
            dst.write_bytes(data)
    doc.close()
    if not count:
        raise ToolError("Bu PDF'te çıkarılacak resim bulunamadı.")
    job.log(f"   {count} resim çıkarıldı.")
    return [folder]


register(Tool(
    "extract_images", "PDF'teki Resimleri Çıkar", "from_pdf",
    "PDF'in içine gömülü fotoğraf ve görselleri orijinal kalitesinde dışarı aktarır.", "📤",
    PDF_EXTS, run_extract_images, [
        Option("format", "Kayıt biçimi", "choice", "original",
               [("original", "Orijinal biçim (kayıpsız)"), ("png", "Hepsi PNG"), ("jpg", "Hepsi JPG")]),
        Option("min_size", "Bundan küçük resimleri atla (simge, çizgi vb.)", "int", 40, minimum=0, maximum=2000,
               suffix=" px"),
        PAGES,
    ], keywords="resim çıkar fotoğraf görsel", number=12))
