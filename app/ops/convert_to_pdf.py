"""1-6: Word, Excel, PowerPoint, resim, metin ve web sayfasını PDF'ye dönüştürme."""
from __future__ import annotations

import html
from pathlib import Path

import pymupdf as fitz

from .. import office
from ..core import Option, Tool, ToolError, register
from ..paths import FONTS_DIR, FONT_FILES
from ..utils import (EXCEL_EXTS, IMAGE_EXTS, MM, PAGE_SIZES, PAGE_SIZE_CHOICES, PPT_EXTS, WORD_EXTS,
                     image_frames, image_to_bytes, has_alpha)
from . import webprint

QUALITY = Option("quality", "Kalite", "choice", "print",
                 [("print", "Yüksek (baskı kalitesi)"), ("screen", "Küçük dosya (ekran için)")])


# ------------------------------------------------------------------ 1 Word → PDF
def run_word(job, src: Path):
    dst = job.out(src, "", ".pdf")
    office.word_to_pdf(job, src, dst, job["quality"], job["bookmarks"], job["markup"], job["pdfa"])
    return [dst]


register(Tool(
    "word_to_pdf", "Word → PDF", "to_pdf", "Word belgelerini birebir görünümle PDF'ye çevirir.", "📘",
    WORD_EXTS, run_word, [
        QUALITY,
        Option("bookmarks", "Başlıklardan yer imi (içindekiler) oluştur", "bool", True),
        Option("markup", "İzlenen değişiklikleri ve yorumları dahil et", "bool", False),
        Option("pdfa", "Arşiv uyumlu PDF/A olarak kaydet", "bool", False,
               help="Resmi kurumların istediği uzun süreli arşiv biçimi."),
    ], needs=("office",), keywords="doc docx rtf odt kelime", number=1))


# ------------------------------------------------------------------ 2 Excel → PDF
def run_excel(job, src: Path):
    dst = job.out(src, "", ".pdf")
    office.excel_to_pdf(job, src, dst, job["scope"], job["fit"], job["orientation"], job["paper"],
                        job["gridlines"], job["ignore_print_areas"], job["quality"])
    return [dst]


register(Tool(
    "excel_to_pdf", "Excel → PDF", "to_pdf", "Excel tablolarını sayfaya sığdırarak PDF yapar.", "📗",
    EXCEL_EXTS, run_excel, [
        Option("scope", "Hangi sayfalar", "choice", "all",
               [("all", "Tüm çalışma sayfaları"), ("active", "Yalnızca etkin sayfa")]),
        Option("fit", "Sığdırma", "choice", "width", [
            ("none", "Excel'deki yazdırma ayarları"),
            ("width", "Tüm sütunları tek sayfa genişliğine sığdır"),
            ("page", "Her çalışma sayfasını tek PDF sayfasına sığdır"),
        ]),
        Option("orientation", "Yönlendirme", "choice", "auto",
               [("auto", "Dosyadaki ayar"), ("portrait", "Dikey"), ("landscape", "Yatay")]),
        Option("paper", "Kâğıt", "choice", "keep", [("keep", "Dosyadaki ayar"), ("A4", "A4"), ("A3", "A3")]),
        Option("gridlines", "Kılavuz çizgilerini yazdır", "bool", False),
        Option("ignore_print_areas", "Yazdırma alanlarını yok say (tüm veriyi al)", "bool", False),
        QUALITY,
    ], needs=("office",), keywords="xls xlsx csv tablo hesap", number=2))


# ------------------------------------------------------------------ 3 PowerPoint → PDF
def run_ppt(job, src: Path):
    dst = job.out(src, "", ".pdf")
    office.ppt_to_pdf(job, src, dst, job["output"], job["hidden"], job["quality"])
    return [dst]


register(Tool(
    "ppt_to_pdf", "PowerPoint → PDF", "to_pdf", "Sunumları slayt, notlu sayfa ya da el notu olarak PDF yapar.",
    "📙", PPT_EXTS, run_ppt, [
        Option("output", "Çıktı düzeni", "choice", "slides", [
            ("slides", "Slaytlar"), ("notes", "Konuşmacı notlu sayfalar"),
            ("h1", "El notu: sayfada 1 slayt"), ("h2", "El notu: sayfada 2 slayt"),
            ("h3", "El notu: sayfada 3 slayt (not satırlı)"), ("h4", "El notu: sayfada 4 slayt"),
            ("h6", "El notu: sayfada 6 slayt"), ("h9", "El notu: sayfada 9 slayt"),
            ("outline", "Yalnızca ana hat (metin)"),
        ]),
        Option("hidden", "Gizli slaytları da dahil et", "bool", False),
        QUALITY,
    ], needs=("office",), keywords="ppt pptx sunum slayt", number=3))


# ------------------------------------------------------------------ 4 Resim → PDF
def _page_rect_for(img_w_pt, img_h_pt, size, orientation):
    if size == "fit":
        return fitz.Rect(0, 0, img_w_pt, img_h_pt)
    w, h = PAGE_SIZES[size]
    landscape = orientation == "landscape" or (orientation == "auto" and img_w_pt > img_h_pt)
    if landscape:
        w, h = h, w
    return fitz.Rect(0, 0, w, h)


def _add_image_page(doc, img, raw: bytes | None, opts):
    dpi = img.info.get("dpi", (96, 96))[0] or 96
    dpi = dpi if 50 <= dpi <= 1200 else 96
    w_pt, h_pt = img.width * 72 / dpi, img.height * 72 / dpi
    if opts["page_size"] == "fit":
        # Çok küçük/çok büyük resimlerde makul bir sayfa boyutu
        scale = 1.0
        longest = max(w_pt, h_pt)
        if longest > 1600:
            scale = 1600 / longest
        elif longest < 200:
            scale = 200 / longest
        w_pt, h_pt = w_pt * scale, h_pt * scale
    margin = {"none": 0, "small": 10 * MM, "big": 20 * MM}[opts["margin"]]
    prect = _page_rect_for(w_pt + 2 * margin, h_pt + 2 * margin, opts["page_size"], opts["orientation"])
    page = doc.new_page(width=prect.width, height=prect.height)
    area = fitz.Rect(margin, margin, prect.width - margin, prect.height - margin)
    if opts["compress"] or raw is None:
        if has_alpha(img) and not opts["compress"]:
            data = image_to_bytes(img, "PNG")
        else:
            work = img.copy()
            if opts["compress"]:
                max_px = 2000
                if max(work.size) > max_px:
                    work.thumbnail((max_px, max_px))
            data = image_to_bytes(work, "JPEG", 82 if opts["compress"] else 95)
    else:
        data = raw
    page.insert_image(area, stream=data, keep_proportion=True)


def run_images(job):
    files = job.files
    doc = None
    outputs = []
    combine = job["combine"]
    total_frames = len(files)
    for i, f in enumerate(files):
        job.progress(i / total_frames, f.name)
        frames = image_frames(f)
        raw = None
        if len(frames) == 1 and f.suffix.lower() in (".jpg", ".jpeg", ".jpe", ".jfif"):
            from PIL import Image
            with Image.open(f) as probe:
                orient = (probe.getexif() or {}).get(0x0112, 1)
                if orient in (1, None) and probe.mode in ("RGB", "L", "CMYK"):
                    raw = f.read_bytes()
        if doc is None:
            doc = fitz.open()
        for fr in frames:
            _add_image_page(doc, fr, raw if len(frames) == 1 else None, job.opts)
        if not combine:
            dst = job.out(f, "", ".pdf")
            doc.save(str(dst), garbage=3, deflate=True)
            doc.close()
            doc = None
            outputs.append(dst)
    if combine and doc is not None:
        name = (job["output_name"] or "").strip() or files[0].stem
        dst = job.out(files[0], "", ".pdf", name=name)
        doc.save(str(dst), garbage=3, deflate=True)
        doc.close()
        outputs.append(dst)
    return outputs


register(Tool(
    "images_to_pdf", "Resim → PDF", "to_pdf",
    "JPG, PNG, HEIC, TIFF ve diğer resimleri PDF yapar; birden fazla resmi tek PDF'de toplar.", "🌄",
    IMAGE_EXTS + (".svg",), run_images, [
        Option("combine", "Tüm resimleri tek PDF'de birleştir", "bool", True,
               help="Kapalıysa her resim ayrı bir PDF olur. Sıra, listedeki sıradır."),
        Option("output_name", "Birleşik dosyanın adı", "text", "", placeholder="Boş bırakılırsa ilk resmin adı",
               show_if={"combine": True}),
        Option("page_size", "Sayfa boyutu", "choice", "A4", [("fit", "Resim boyutunda")] + PAGE_SIZE_CHOICES),
        Option("orientation", "Yönlendirme", "choice", "auto",
               [("auto", "Otomatik (resme göre)"), ("portrait", "Dikey"), ("landscape", "Yatay")],
               show_if={"page_size": ("A4", "A3", "A5", "Letter", "Legal")}),
        Option("margin", "Kenar boşluğu", "choice", "small",
               [("none", "Yok"), ("small", "Küçük (1 cm)"), ("big", "Büyük (2 cm)")]),
        Option("compress", "Resimleri sıkıştır (daha küçük PDF)", "bool", False),
    ], batch=False, keywords="jpg png heic tiff fotoğraf görüntü", number=4))


# ------------------------------------------------------------------ 5 Metin → PDF
def read_text_file(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for enc in ("utf-8", "cp1254"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def text_to_pdf(text: str, dst: Path, font_key: str, size: float, page_size: str, landscape: bool,
                margin_mm: float, job=None):
    w, h = PAGE_SIZES.get(page_size, PAGE_SIZES["A4"])
    if landscape:
        w, h = h, w
    m = margin_mm * MM
    font_name = FONT_FILES.get(font_key, "arial.ttf")
    body = "\n".join(html.escape(line) or "&nbsp;" for line in text.replace("\t", "    ").splitlines())
    css = (f"@font-face {{font-family: tf; src: url({font_name});}} "
           f"body {{font-family: tf; font-size: {size}pt; line-height: 1.35;}} "
           f"pre {{white-space: pre-wrap; font-family: tf; margin: 0;}}")
    story = fitz.Story(html=f"<pre>{body}</pre>", user_css=css, archive=fitz.Archive(str(FONTS_DIR)))
    writer = fitz.DocumentWriter(str(dst))
    mediabox = fitz.Rect(0, 0, w, h)
    where = fitz.Rect(m, m, w - m, h - m)
    more = 1
    pages = 0
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        pages += 1
        if job and pages % 20 == 0:
            job.check()
    writer.close()


def run_text(job, src: Path):
    dst = job.out(src, "", ".pdf")
    text = read_text_file(src)
    text_to_pdf(text, dst, job["font"], job["size"], job["page_size"], job["landscape"], job["margin"], job)
    return [dst]


register(Tool(
    "text_to_pdf", "Metin (TXT) → PDF", "to_pdf", "Düz metin dosyalarını Türkçe karakter sorunu olmadan PDF yapar.",
    "📃", (".txt", ".log", ".md", ".csv", ".json", ".xml", ".ini", ".cfg", ".py", ".bat", ".sql", ".srt"),
    run_text, [
        Option("font", "Yazı tipi", "choice", "consolas", [
            ("consolas", "Consolas (eş aralıklı)"), ("courier", "Courier New (eş aralıklı)"),
            ("arial", "Arial"), ("calibri", "Calibri"), ("times", "Times New Roman")]),
        Option("size", "Yazı boyutu", "float", 10, minimum=5, maximum=36, step=0.5, suffix=" pt"),
        Option("page_size", "Sayfa boyutu", "choice", "A4", PAGE_SIZE_CHOICES),
        Option("landscape", "Yatay sayfa", "bool", False),
        Option("margin", "Kenar boşluğu", "float", 18, minimum=0, maximum=60, suffix=" mm"),
    ], keywords="txt metin not log", number=5))


# ------------------------------------------------------------------ 6 HTML / web → PDF
def run_html(job):
    targets: list[tuple[str, Path | None]] = []
    for f in job.files:
        targets.append((f.resolve().as_uri(), f))
    for line in (job["urls"] or "").splitlines():
        url = line.strip()
        if not url:
            continue
        if not url.lower().startswith(("http://", "https://", "file:")):
            url = "https://" + url
        targets.append((url, None))
    if not targets:
        raise ToolError("Dönüştürülecek bir HTML dosyası ekleyin ya da web adresi yazın.")
    outputs = []
    with webprint.EdgePrinter() as printer:
        for i, (url, src) in enumerate(targets):
            job.progress(i / len(targets), url if src is None else src.name)
            job.log(f"▶ {src.name if src else url}")
            if src is not None:
                dst = job.out(src, "", ".pdf")
            else:
                dst = job.out(None, "", ".pdf", name=webprint.name_from_url(url))
            try:
                printer.print_to_pdf(url, dst, paper=job["paper"], landscape=job["landscape"],
                                     background=job["background"], margin_mm=job["margin"],
                                     header_footer=job["header_footer"], wait=job["wait"])
                outputs.append(dst)
            except ToolError as e:
                job.log(f"   ✖ {e}")
    return outputs


register(Tool(
    "html_to_pdf", "Web Sayfası / HTML → PDF", "to_pdf",
    "HTML dosyalarını ya da web adreslerini Microsoft Edge ile PDF'ye çevirir.", "🌐",
    (".html", ".htm", ".mht", ".mhtml", ".xhtml", ".svg"), run_html, [
        Option("urls", "Web adresleri (her satıra bir)", "multiline", "",
               placeholder="https://ornek.com\nhttps://..."),
        Option("paper", "Kâğıt", "choice", "A4", PAGE_SIZE_CHOICES),
        Option("landscape", "Yatay sayfa", "bool", False),
        Option("background", "Arka plan renk ve resimlerini yazdır", "bool", True),
        Option("margin", "Kenar boşluğu", "float", 10, minimum=0, maximum=50, suffix=" mm"),
        Option("header_footer", "Üst/alt bilgiye tarih ve adres ekle", "bool", False),
        Option("wait", "Sayfa yüklendikten sonra bekleme", "float", 1.5, minimum=0, maximum=30, step=0.5,
               suffix=" sn", help="Geç yüklenen içerik için artırın."),
    ], batch=False, min_files=0, needs=("edge",), keywords="html web site url internet", number=6))
