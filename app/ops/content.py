"""27-29, 32-34: Sayfa numarası, filigran, üst/alt bilgi, karartma, form düzleştirme, belge bilgileri."""
from __future__ import annotations

import io
import math
import re
from datetime import datetime
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from ..core import Option, Tool, ToolError, register
from ..paths import FONT_CHOICES
from ..utils import (MM, PDF_EXTS, POSITION_CHOICES, anchor_point, draw_text, hex_to_rgb, load_image, open_pdf,
                     parse_pages, save_pdf, text_width, vis_rect)

PAGES_ALL = Option("pages", "Hangi sayfalara", "pages", "", placeholder="Boş = tümü · ör: 2-son, tek")
FONT_OPT = Option("font", "Yazı tipi", "choice", "arial", FONT_CHOICES)


# ------------------------------------------------------------------ 27 Sayfa numarası
NUMBER_FORMATS = [
    ("{n}", "1"), ("Sayfa {n}", "Sayfa 1"), ("{n} / {t}", "1 / 10"), ("Sayfa {n} / {t}", "Sayfa 1 / 10"),
    ("- {n} -", "- 1 -"), ("{n}. sayfa", "1. sayfa"), ("Page {n} of {t}", "Page 1 of 10"),
]


def run_page_numbers(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    if job["skip_first"] and pages and pages[0] == 0:
        pages = pages[1:]
    start = int(job["start"])
    total = len(pages) + start - 1
    size = float(job["size"])
    margin = float(job["margin"]) * MM
    for i, p in enumerate(pages):
        page = doc[p]
        text = job["format"].replace("{n}", str(start + i)).replace("{t}", str(total))
        pos = job["position"]
        if pos.endswith("o"):  # dış kenar: tek sayfalar sağda, çift sayfalar solda
            pos = pos[0] + ("r" if (start + i) % 2 == 1 else "l")
        w = text_width(text, size, job["font"])
        x, y = anchor_point(page.rect, pos, w, size, margin)
        draw_text(page, x, y + size * 0.8, text, size, job["font"], job["color"])
    dst = job.out(src, "_numarali", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


register(Tool(
    "page_numbers", "Sayfa Numarası Ekle", "edit", "Sayfalara istediğiniz konum ve biçimde numara ekler.", "🔢",
    PDF_EXTS, run_page_numbers, [
        Option("position", "Konum", "choice", "bc", [
            ("bc", "Alt orta"), ("br", "Alt sağ"), ("bl", "Alt sol"), ("bo", "Alt dış kenar (kitap)"),
            ("tc", "Üst orta"), ("tr", "Üst sağ"), ("tl", "Üst sol"), ("to", "Üst dış kenar (kitap)")]),
        Option("format", "Biçim", "choice", "{n}", NUMBER_FORMATS),
        Option("start", "Başlangıç numarası", "int", 1, minimum=0, maximum=100000),
        Option("skip_first", "İlk sayfada (kapak) gösterme", "bool", False),
        Option("size", "Yazı boyutu", "float", 11, minimum=5, maximum=72, suffix=" pt"),
        FONT_OPT,
        Option("color", "Renk", "color", "#000000"),
        Option("margin", "Kenardan uzaklık", "float", 10, minimum=0, maximum=60, suffix=" mm"),
        PAGES_ALL,
    ], keywords="sayfa numarası numaralandır", number=27))


# ------------------------------------------------------------------ 28 Filigran
def _watermark_image_bytes(path: Path, opacity: float) -> tuple[bytes, float]:
    img = load_image(path).convert("RGBA")
    if opacity < 1:
        alpha = img.getchannel("A").point(lambda a: int(a * opacity))
        img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue(), img.width / img.height


def run_watermark(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    opacity = float(job["opacity"]) / 100
    overlay = job["layer"] == "over"
    img_data = None
    if job["type"] == "image":
        f = Path(job["image"] or "")
        if not f.is_file():
            raise ToolError("Filigran olarak kullanılacak resmi seçin.")
        img_data, aspect = _watermark_image_bytes(f, opacity)
    xref = 0
    for i, p in enumerate(pages):
        job.progress(i / len(pages))
        page = doc[p]
        pr = page.rect
        if job["type"] == "text":
            text = job["text"] or "GİZLİ"
            size = float(job["size"])
            angle = {"diag": 45, "horiz": 0, "vert": 90}[job["angle"]]
            w = text_width(text, size, job["font"])
            spots = []
            if job["position"] == "tile":
                step_x, step_y = w + size * 3, size * 6
                y = pr.y0 + size * 2
                while y < pr.y1 + size:
                    x = pr.x0 - w / 2 + (step_x / 2 if int(y / step_y) % 2 else 0)
                    while x < pr.x1:
                        spots.append((x + w / 2, y))
                        x += step_x
                    y += step_y
            else:
                bx, by = anchor_point(pr, job["position"], w, size, 20 * MM if job["position"] != "mc" else 0)
                spots.append((bx + w / 2, by + size / 2))
            for cx, cy in spots:
                # yazıyı merkezi etrafında döndür
                rad = math.radians(angle)
                x0 = cx - math.cos(rad) * w / 2 - math.sin(rad) * size * 0.35
                y0 = cy + math.sin(rad) * w / 2 + math.cos(rad) * size * 0.35
                draw_text(page, x0, y0, text, size, job["font"], job["color"], opacity, angle, overlay)
        else:
            scale = float(job["img_scale"]) / 100
            w = pr.width * scale
            h = w / aspect
            spots = []
            if job["position"] == "tile":
                y = pr.y0 + h * 0.3
                while y < pr.y1:
                    x = pr.x0 + w * 0.3
                    while x < pr.x1:
                        spots.append(fitz.Rect(x, y, x + w, y + h))
                        x += w * 1.6
                    y += h * 1.8
            else:
                x, y = anchor_point(pr, job["position"], w, h, 20 * MM if job["position"] != "mc" else 0)
                spots.append(fitz.Rect(x, y, x + w, y + h))
            for r in spots:
                xref = page.insert_image(vis_rect(page, r), stream=img_data if not xref else None, xref=xref,
                                         overlay=overlay, rotate=page.rotation)
    dst = job.out(src, "_filigranli", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


WM_POSITIONS = [("mc", "Tam orta"), ("tile", "Tüm sayfaya döşe (tekrarla)")] + [c for c in POSITION_CHOICES if c[0] != "mc"]

register(Tool(
    "watermark", "Filigran Ekle", "edit", "PDF sayfalarına yarı saydam yazı ya da logo filigranı ekler.", "💧",
    PDF_EXTS, run_watermark, [
        Option("type", "Filigran türü", "choice", "text", [("text", "Yazı"), ("image", "Resim / logo")]),
        Option("text", "Yazı", "text", "GİZLİ", show_if={"type": "text"}),
        Option("image", "Resim dosyası", "file", "", file_filter="Resimler (*.png *.jpg *.jpeg *.webp *.bmp *.gif)",
               show_if={"type": "image"}),
        Option("position", "Konum", "choice", "mc", WM_POSITIONS),
        Option("angle", "Açı", "choice", "diag", [("diag", "Çapraz (45°)"), ("horiz", "Yatay"), ("vert", "Dikey")],
               show_if={"type": "text"}),
        Option("size", "Yazı boyutu", "float", 60, minimum=6, maximum=300, suffix=" pt", show_if={"type": "text"}),
        Option("font", "Yazı tipi", "choice", "arial_bold", FONT_CHOICES, show_if={"type": "text"}),
        Option("color", "Renk", "color", "#C0392B", show_if={"type": "text"}),
        Option("img_scale", "Resim genişliği (sayfanın yüzdesi)", "int", 40, minimum=5, maximum=100, suffix=" %",
               show_if={"type": "image"}),
        Option("opacity", "Opaklık", "int", 25, minimum=5, maximum=100, suffix=" %"),
        Option("layer", "Katman", "choice", "over", [("over", "İçeriğin üstünde"), ("under", "İçeriğin altında")]),
        PAGES_ALL,
    ], keywords="filigran damga logo gizli taslak", number=28))


# ------------------------------------------------------------------ 29 Üst / alt bilgi
def _fill(template: str, n: int, t: int, src: Path) -> str:
    now = datetime.now()
    return (template.replace("{sayfa}", str(n)).replace("{toplam}", str(t))
            .replace("{tarih}", now.strftime("%d.%m.%Y")).replace("{saat}", now.strftime("%H:%M"))
            .replace("{dosya}", src.stem))


def run_header_footer(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    if job["skip_first"] and pages and pages[0] == 0:
        pages = pages[1:]
    size = float(job["size"])
    margin = float(job["margin"]) * MM
    slots = [("header_left", "tl"), ("header_center", "tc"), ("header_right", "tr"),
             ("footer_left", "bl"), ("footer_center", "bc"), ("footer_right", "br")]
    if not any((job[k] or "").strip() for k, _ in slots):
        raise ToolError("En az bir üst ya da alt bilgi alanı doldurun.")
    total = doc.page_count
    for p in pages:
        page = doc[p]
        for key, pos in slots:
            tpl = (job[key] or "").strip()
            if not tpl:
                continue
            text = _fill(tpl, p + 1, total, src)
            w = text_width(text, size, job["font"])
            x, y = anchor_point(page.rect, pos, w, size, margin)
            draw_text(page, x, y + size * 0.8, text, size, job["font"], job["color"])
        if job["line"]:
            pr = page.rect
            col = hex_to_rgb(job["color"])
            if any((job[k] or "").strip() for k in ("header_left", "header_center", "header_right")):
                yy = pr.y0 + margin + size * 1.4
                page.draw_line(vis_point_pair(page, pr.x0 + margin, yy), vis_point_pair(page, pr.x1 - margin, yy),
                               color=col, width=0.5)
            if any((job[k] or "").strip() for k in ("footer_left", "footer_center", "footer_right")):
                yy = pr.y1 - margin - size * 1.4
                page.draw_line(vis_point_pair(page, pr.x0 + margin, yy), vis_point_pair(page, pr.x1 - margin, yy),
                               color=col, width=0.5)
    dst = job.out(src, "_ust-alt-bilgili", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


def vis_point_pair(page, x, y):
    return fitz.Point(x, y) * page.derotation_matrix


register(Tool(
    "header_footer", "Üst Bilgi / Alt Bilgi", "edit",
    "Her sayfanın üstüne ve altına yazı ekler: kurum adı, tarih, dosya adı, sayfa numarası…", "📰",
    PDF_EXTS, run_header_footer, [
        Option("header_left", "Üst sol", "text", "", placeholder="ör: {dosya}"),
        Option("header_center", "Üst orta", "text", "", placeholder="ör: Kurum Adı"),
        Option("header_right", "Üst sağ", "text", "", placeholder="ör: {tarih}"),
        Option("footer_left", "Alt sol", "text", ""),
        Option("footer_center", "Alt orta", "text", "Sayfa {sayfa} / {toplam}"),
        Option("footer_right", "Alt sağ", "text", ""),
        Option("line", "Ayırıcı çizgi çiz", "bool", False),
        Option("skip_first", "İlk sayfada (kapak) gösterme", "bool", False),
        Option("size", "Yazı boyutu", "float", 9, minimum=5, maximum=48, suffix=" pt"),
        FONT_OPT,
        Option("color", "Renk", "color", "#333333"),
        Option("margin", "Kenardan uzaklık", "float", 10, minimum=0, maximum=60, suffix=" mm"),
        PAGES_ALL,
    ], keywords="üst bilgi alt bilgi başlık header footer tarih", number=29,
    note="Kullanılabilecek alanlar: {sayfa}  {toplam}  {tarih}  {saat}  {dosya}"))


# ------------------------------------------------------------------ 32 Karartma (arama ile)
def _tc_valid(s: str) -> bool:
    d = [int(c) for c in s]
    if len(d) != 11 or d[0] == 0:
        return False
    d10 = ((d[0] + d[2] + d[4] + d[6] + d[8]) * 7 - (d[1] + d[3] + d[5] + d[7])) % 10
    return d10 == d[9] and sum(d[:10]) % 10 == d[10]


PATTERNS = {
    "tc": (re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)"), _tc_valid),
    "phone": (re.compile(r"(?<!\d)(?:\+?90[\s\-]?)?\(?0?[2-5]\d{2}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}(?!\d)"), None),
    "email": (re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+"), None),
    "iban": (re.compile(r"\b[A-Z]{2}\d{2}(?:\s?[A-Z0-9]{4}){3,7}(?:\s?[A-Z0-9]{1,4})?\b"), None),
}


def find_rects(page: fitz.Page, regexes: list[tuple[re.Pattern, callable]]) -> list[fitz.Rect]:
    """Paragraf (blok) içinde arar; satır sonunda bölünen eşleşmeler de bulunur. Satır başına bir dikdörtgen döner."""
    rects = []
    raw = page.get_text("rawdict", flags=0)
    for block in raw["blocks"]:
        chars: list[tuple[str, fitz.Rect | None, int]] = []
        for li, line in enumerate(block.get("lines", [])):
            if li:
                chars.append((" ", None, -1))
            for span in line["spans"]:
                for c in span["chars"]:
                    chars.append(("-" if c["c"] == "­" else c["c"], fitz.Rect(c["bbox"]), li))
        text = "".join(c[0] for c in chars)
        for rx, validator in regexes:
            for m in rx.finditer(text):
                if validator and not validator(re.sub(r"\D", "", m.group())):
                    continue
                per_line: dict[int, fitz.Rect] = {}
                for ch, r, li in chars[m.start():m.end()]:
                    if r is not None and not r.is_empty:
                        per_line[li] = per_line.get(li, fitz.Rect(r)) | r
                rects.extend(per_line.values())
    return rects


def write_label(page: fitz.Page, rects, label: str, color: str):
    """Karartılan alanların ortasına (Türkçe destekli yazı tipiyle) etiket yazar."""
    for r in rects:
        v = fitz.Rect(r) * page.rotation_matrix
        if v.height > v.width * 2:  # dikey yazı satırı: etiket sığmaz
            continue
        size = min(10.0, v.height * 0.72)
        unit = text_width(label, 1, "arial_bold")
        size = min(size, v.width * 0.92 / unit) if unit else size
        if size < 3:
            continue
        w = unit * size
        draw_text(page, v.x0 + (v.width - w) / 2, v.y0 + (v.height + size * 0.7) / 2, label, size, "arial_bold", color)


def run_redact(job, src: Path):
    doc = open_pdf(src)
    regexes: list[tuple[re.Pattern, callable]] = []
    flags = 0 if job["case"] else re.IGNORECASE
    for term in (job["terms"] or "").splitlines():
        term = term.strip()
        if term:
            regexes.append((re.compile(re.escape(term), flags), None))
    for key in ("tc", "phone", "email", "iban"):
        if job["p_" + key]:
            regexes.append(PATTERNS[key])
    if not regexes:
        raise ToolError("Karartılacak kelimeleri yazın ya da hazır bir bilgi türü seçin.")
    fill = hex_to_rgb(job["fill"])
    label = (job["label"] or "").strip() or None
    total = 0
    no_text_pages = 0
    for p in range(doc.page_count):
        job.progress(p / doc.page_count, f"Sayfa {p + 1}")
        page = doc[p]
        if not page.get_text("text").strip():
            no_text_pages += 1
            continue
        rects = find_rects(page, regexes)
        for r in rects:
            page.add_redact_annot(r, fill=fill, cross_out=False)
        if rects:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
            total += len(rects)
            if label:
                write_label(page, rects, label, "#FFFFFF" if sum(fill) < 1.5 else "#000000")
    if job["scrub"]:
        doc.set_metadata({})
        doc.del_xml_metadata()
    if no_text_pages:
        job.log(f"   Uyarı: {no_text_pages} sayfada yazı yok (taranmış olabilir); önce OCR uygulayın.")
    if not total:
        doc.close()
        job.log("   Eşleşen bir şey bulunamadı; dosya değiştirilmedi.")
        return []
    dst = job.out(src, "_karartilmis", ".pdf")
    save_pdf(doc, dst, garbage=4, clean=True)
    doc.close()
    job.log(f"   {total} alan kalıcı olarak karartıldı.")
    return [dst]


register(Tool(
    "redact", "Karartma (Gizli Bilgi Silme)", "edit",
    "TC kimlik no, telefon, e-posta, IBAN ya da yazdığınız kelimeleri bulup kalıcı olarak siler ve karartır.", "⬛",
    PDF_EXTS, run_redact, [
        Option("terms", "Karartılacak kelimeler (her satıra bir)", "multiline", "", placeholder="ör:\nAhmet Yılmaz\nGizli Proje"),
        Option("p_tc", "TC kimlik numaraları", "bool", False),
        Option("p_phone", "Telefon numaraları", "bool", False),
        Option("p_email", "E-posta adresleri", "bool", False),
        Option("p_iban", "IBAN numaraları", "bool", False),
        Option("case", "Büyük/küçük harf duyarlı", "bool", False),
        Option("fill", "Karartma rengi", "color", "#000000"),
        Option("label", "Karartılan yere yazılacak yazı (isteğe bağlı)", "text", "", placeholder="ör: GİZLİ"),
        Option("scrub", "Belge bilgilerini (yazar vb.) de temizle", "bool", True),
    ], keywords="karart sansür gizle kvkk tc kimlik redact", number=32,
    note="Yazı yalnızca üstü kapatılmaz, dosyadan tamamen silinir. Elle alan seçmek için 'PDF Düzenle' aracını kullanın."))


# ------------------------------------------------------------------ 33 (yardımcı) Form düzleştirme
def run_flatten(job, src: Path):
    doc = open_pdf(src)
    has_forms = any(True for p in doc for _ in p.widgets())
    has_annots = any(True for p in doc for _ in p.annots())
    if not has_forms and not has_annots:
        doc.close()
        raise ToolError("Bu PDF'te form alanı ya da not bulunmuyor.")
    doc.bake(annots=job["annots"], widgets=True)
    dst = job.out(src, "_duzlestirilmis", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


register(Tool(
    "flatten", "Formu Düzleştir", "edit",
    "Doldurulmuş form alanlarını ve notları sayfaya kalıcı olarak işler; artık değiştirilemez.", "📌",
    PDF_EXTS, run_flatten, [
        Option("annots", "Notları ve işaretlemeleri de düzleştir", "bool", True),
    ], keywords="form düzleştir flatten kalıcı", number=33))


# ------------------------------------------------------------------ 34 Belge bilgileri
META_FIELDS = [("title", "Başlık"), ("author", "Yazar"), ("subject", "Konu"), ("keywords", "Anahtar kelimeler"),
               ("creator", "Oluşturan uygulama"), ("producer", "Üretici")]


def prefill_meta(files: list[Path]) -> dict:
    if len(files) != 1:
        return {}
    try:
        doc = fitz.open(str(files[0]))
        meta = doc.metadata or {}
        doc.close()
    except Exception:
        return {}
    return {k: meta.get(k) or "" for k, _ in META_FIELDS}


def run_metadata(job, src: Path):
    doc = open_pdf(src)
    if job["clear"]:
        doc.set_metadata({})
        doc.del_xml_metadata()
    else:
        meta = dict(doc.metadata or {})
        for k, _ in META_FIELDS:
            v = job[k]
            if v is not None and (v != "" or len(job.files) == 1):
                meta[k] = v
        meta["modDate"] = fitz.get_pdf_now()
        doc.set_metadata({k: v for k, v in meta.items() if k in
                          ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate")})
    dst = job.out(src, "_bilgiler", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


register(Tool(
    "metadata", "Belge Bilgilerini Düzenle", "edit",
    "PDF'in başlık, yazar, konu ve anahtar kelime bilgilerini değiştirir ya da tamamen temizler.", "🏷️",
    PDF_EXTS, run_metadata, [
        Option("clear", "Tüm bilgileri temizle (gizlilik)", "bool", False),
    ] + [Option(k, label, "text", "", show_if={"clear": False}) for k, label in META_FIELDS],
    prefill=prefill_meta, keywords="meta veri yazar başlık bilgi özellikler", number=34,
    note="Tek dosya eklediğinizde mevcut bilgiler kutulara otomatik gelir. Birden çok dosyada boş kutular değiştirilmez."))
