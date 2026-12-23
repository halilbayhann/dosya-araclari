"""39-43: PDF, PowerPoint, Word/Excel ve resim sıkıştırma; PDF'yi siyah-beyaza çevirme."""
from __future__ import annotations

import io
import re
import shutil
import zipfile
from pathlib import Path

import pymupdf as fitz
from PIL import Image

from .. import office
from ..core import Option, Tool, ToolError, register
from ..utils import (IMAGE_EXTS, PDF_EXTS, has_alpha, human_size, image_format_for, load_image, open_pdf,
                     RASTER_SAVE_EXTS, size_change)

# ------------------------------------------------------------------ 39 PDF sıkıştır
PDF_LEVELS = [
    ("low", "Az sıkıştırma (en iyi kalite)", 200, 85),
    ("medium", "Önerilen (iyi kalite, iyi sıkıştırma)", 150, 72),
    ("high", "Yüksek sıkıştırma (daha düşük kalite)", 110, 55),
    ("extreme", "En yüksek (en küçük dosya)", 72, 40),
]
SAVE_OPTS = dict(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True, clean=True, use_objstms=1)


def shrink_document(doc: fitz.Document, dpi: int, quality: int, gray: bool = False, strip: bool = False,
                    keep_lossless: bool = False):
    """Açık belgenin resimlerini küçültür, yazı tiplerini alt kümeye indirir (belge yerinde değişir)."""
    try:
        doc.rewrite_images(dpi_threshold=int(dpi * 1.1) + 1, dpi_target=dpi, quality=quality, lossy=True,
                           lossless=not keep_lossless, bitonal=False, color=True, gray=True)
    except Exception:
        pass
    if gray:
        # Sıra önemli: recolor'dan sonra rewrite_images çalışırsa (ya da set_to_gray) resimler bozuluyor
        try:
            doc.recolor(1)
        except Exception:
            pass
    try:
        doc.subset_fonts()
    except Exception:
        pass
    if strip:
        try:
            doc.scrub(attached_files=False, clean_pages=False, embedded_files=False, hidden_text=False,
                      javascript=True, metadata=True, redactions=False, remove_links=False, reset_fields=False,
                      reset_responses=False, thumbnails=True, xml_metadata=True)
        except Exception:
            pass


def _compress_pdf_bytes(src: Path, dpi: int, quality: int, gray: bool, strip: bool, keep_lossless: bool) -> bytes:
    doc = open_pdf(src)
    try:
        shrink_document(doc, dpi, quality, gray, strip, keep_lossless)
        return doc.tobytes(**SAVE_OPTS)
    finally:
        doc.close()


def run_compress_pdf(job, src: Path):
    before = src.stat().st_size
    gray, strip = job["gray"], job["strip"]
    if job["mode"] == "target":
        target = float(job["target_mb"]) * 1024 * 1024
        best = None
        for i, (key, _, dpi, q) in enumerate(PDF_LEVELS):
            job.progress(i / len(PDF_LEVELS), f"Deneniyor: {key}")
            data = _compress_pdf_bytes(src, dpi, q, gray, strip, False)
            if best is None or len(data) < len(best):
                best = data
            if len(data) <= target:
                break
        data = best
        if len(data) > target:
            job.log(f"   Hedefe ulaşılamadı; en küçük hâli: {human_size(len(data))}")
    elif job["mode"] == "custom":
        data = _compress_pdf_bytes(src, int(job["dpi"]), int(job["quality"]), gray, strip, False)
    else:
        _, _, dpi, q = next(lv for lv in PDF_LEVELS if lv[0] == job["mode"])
        data = _compress_pdf_bytes(src, dpi, q, gray, strip, job["mode"] == "low")
    dst = job.out(src, "_sikistirilmis", ".pdf")
    if len(data) >= before and not gray:
        shutil.copyfile(src, dst)
        job.log(f"   Dosya zaten iyi sıkıştırılmış; daha fazla küçültülemedi ({human_size(before)}).")
    else:
        dst.write_bytes(data)
        job.log("   " + size_change(before, len(data)))
    return [dst]


register(Tool(
    "compress_pdf", "PDF Sıkıştır", "compress", "PDF dosya boyutunu kaliteyi olabildiğince koruyarak küçültür.", "🗜️",
    PDF_EXTS, run_compress_pdf, [
        Option("mode", "Sıkıştırma seviyesi", "choice", "medium",
               [(k, label) for k, label, _, _ in PDF_LEVELS] + [("target", "Hedef boyuta göre"), ("custom", "Özel ayar")]),
        Option("target_mb", "Hedef boyut (en fazla)", "float", 2, minimum=0.05, maximum=2000, step=0.5, suffix=" MB",
               show_if={"mode": "target"}),
        Option("dpi", "Resim çözünürlüğü", "int", 150, minimum=36, maximum=600, suffix=" DPI", show_if={"mode": "custom"}),
        Option("quality", "JPEG kalitesi", "int", 70, minimum=10, maximum=95, suffix=" %", show_if={"mode": "custom"}),
        Option("gray", "Siyah-beyaza çevir (daha da küçülür)", "bool", False),
        Option("strip", "Gereksiz verileri sil (belge bilgileri, küçük resimler, betikler)", "bool", True),
    ], keywords="sıkıştır küçült boyut mb kb compress", number=39))


# ------------------------------------------------------------------ 40/41 Office sıkıştır
OOXML_LEVELS = {"low": (2560, 85), "medium": (1920, 75), "high": (1280, 62), "extreme": (1024, 50)}
OOXML_LEVEL_CHOICES = [("low", "Az (resimler en fazla 2560 px)"), ("medium", "Önerilen (en fazla 1920 px)"),
                       ("high", "Yüksek (en fazla 1280 px)"), ("extreme", "En yüksek (en fazla 1024 px)")]
MEDIA_RE = re.compile(r"^(ppt|word|xl)/media/[^/]+\.(jpe?g|png|bmp|tiff?)$", re.I)
OOXML_EXTS = (".pptx", ".pptm", ".ppsx", ".potx", ".docx", ".docm", ".dotx", ".xlsx", ".xlsm", ".xltx")


def _is_photo(img: Image.Image) -> bool:
    th = img.convert("RGB")
    th.thumbnail((96, 96))
    colors = th.getcolors(96 * 96)
    return colors is None or len(colors) > 2500


def _shrink(data: bytes, max_px: int, quality: int, png_to_jpg: bool) -> tuple[bytes, str] | None:
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception:
        return None
    fmt = img.format
    if getattr(img, "n_frames", 1) > 1:
        return None
    w, h = img.size
    if max(w, h) > max_px:
        s = max_px / max(w, h)
        img = img.resize((max(1, round(w * s)), max(1, round(h * s))), Image.LANCZOS)
    buf = io.BytesIO()
    if fmt == "JPEG":
        if img.mode not in ("RGB", "L", "CMYK"):
            img = img.convert("RGB")
        img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
        return buf.getvalue(), "jpeg"
    alpha = has_alpha(img)
    if png_to_jpg and not alpha and len(data) > 120_000 and _is_photo(img):
        img.convert("RGB").save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
        return buf.getvalue(), "jpeg"
    if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        img = img.convert("RGBA" if alpha else "RGB")
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue(), "png"


def compress_ooxml(job, src: Path, dst: Path, level: str, png_to_jpg: bool) -> tuple[int, int]:
    max_px, quality = OOXML_LEVELS[level]
    with zipfile.ZipFile(src) as zin:
        infos = zin.infolist()
        replaced: dict[str, bytes] = {}
        renames: dict[str, str] = {}
        media = [i for i in infos if MEDIA_RE.match(i.filename)]
        for k, info in enumerate(media):
            job.progress(k / max(1, len(media)) * 0.9, f"Resim {k + 1}/{len(media)}")
            data = zin.read(info.filename)
            res = _shrink(data, max_px, quality, png_to_jpg)
            if not res:
                continue
            new, ext = res
            old_ext = info.filename.rsplit(".", 1)[1].lower()
            same_kind = (old_ext in ("jpg", "jpeg")) == (ext == "jpeg")
            if len(new) >= len(data) * 0.97:
                continue
            replaced[info.filename] = new
            if not same_kind:
                renames[info.filename] = info.filename.rsplit(".", 1)[0] + "." + ext
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
            for info in infos:
                name = info.filename
                data = replaced.get(name)
                if data is None:
                    data = zin.read(name)
                if renames and (name.endswith(".rels") or name == "[Content_Types].xml"):
                    text = data.decode("utf-8")
                    for old, new in renames.items():
                        ob, nb = old.rsplit("/", 1)[1], new.rsplit("/", 1)[1]
                        text = re.sub(r"(media/)" + re.escape(ob) + r'(["\'])', r"\g<1>" + nb + r"\g<2>", text)
                    if name == "[Content_Types].xml":
                        for ext, ctype in (("jpeg", "image/jpeg"), ("png", "image/png")):
                            if any(n.endswith("." + ext) for n in renames.values()) and \
                                    not re.search(r'Extension="' + ext + '"', text, re.I):
                                text = text.replace("</Types>", f'<Default Extension="{ext}" ContentType="{ctype}"/></Types>')
                    data = text.encode("utf-8")
                zi = zipfile.ZipInfo(renames.get(name, name), date_time=info.date_time)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = info.external_attr
                zout.writestr(zi, data)
    return src.stat().st_size, dst.stat().st_size


def run_compress_office(job, src: Path):
    work = src
    ext = src.suffix.lower()
    if ext in (".ppt", ".pps", ".doc", ".xls"):
        kind = {".ppt": "powerpoint", ".pps": "powerpoint", ".doc": "word", ".xls": "excel"}[ext]
        tmp = job.tmp() / (src.stem + {"powerpoint": ".pptx", "word": ".docx", "excel": ".xlsx"}[kind])
        job.log("   Eski biçim önce yeni Office biçimine çevriliyor…")
        if kind == "word":
            office.word_save_as(job, src, tmp, 16)
        elif kind == "excel":
            tmp = office.excel_save_as(job, src, tmp, 51)
        else:
            tmp = office.ppt_save_as(job, src, tmp, 24)
        work = tmp
    if work.suffix.lower() not in OOXML_EXTS:
        raise ToolError("Desteklenmeyen dosya türü.")
    dst = job.out(src, "_sikistirilmis", work.suffix)
    before = src.stat().st_size
    try:
        compress_ooxml(job, work, dst, job["level"], job["png_to_jpg"])
    except zipfile.BadZipFile as e:
        raise ToolError("Dosya bozuk ya da şifreli (şifreli Office dosyaları sıkıştırılamaz).") from e
    after = dst.stat().st_size
    if after >= before:
        dst.unlink(missing_ok=True)
        job.log(f"   Dosyadaki resimler zaten küçük; daha fazla küçültülemedi ({human_size(before)}).")
        return []
    job.log("   " + size_change(before, after))
    return [dst]


OFFICE_COMPRESS_OPTS = [
    Option("level", "Sıkıştırma seviyesi", "choice", "medium", OOXML_LEVEL_CHOICES),
    Option("png_to_jpg", "Fotoğraf içeren PNG'leri JPEG'e çevir (çok daha küçük)", "bool", True),
]

register(Tool(
    "compress_ppt", "PowerPoint Sıkıştır", "compress",
    "Sunumdaki büyük resimleri küçülterek PPTX dosya boyutunu düşürür; slaytlar aynen kalır.", "📙",
    (".pptx", ".pptm", ".ppsx", ".potx", ".ppt", ".pps"), run_compress_office, OFFICE_COMPRESS_OPTS,
    keywords="pptx sunum küçült sıkıştır", number=40))

register(Tool(
    "compress_office", "Word ve Excel Sıkıştır", "compress",
    "Word ve Excel dosyalarındaki resimleri küçülterek dosya boyutunu düşürür.", "📘",
    (".docx", ".docm", ".dotx", ".xlsx", ".xlsm", ".xltx", ".doc", ".xls"), run_compress_office,
    OFFICE_COMPRESS_OPTS, keywords="docx xlsx küçült sıkıştır", number=41))


# ------------------------------------------------------------------ 42 Resim sıkıştır
IMG_LEVELS = {"low": 88, "medium": 76, "high": 60, "extreme": 42}


def _encode(img: Image.Image, fmt: str, q: int, icc: bytes | None, exif: bytes | None) -> bytes:
    buf = io.BytesIO()
    kw = {}
    if icc:
        kw["icc_profile"] = icc
    if exif:
        kw["exif"] = exif
    if fmt == "JPEG":
        im = img
        if im.mode not in ("RGB", "L"):
            from ..utils import flatten_alpha
            im = flatten_alpha(im)
        im.save(buf, "JPEG", quality=q, optimize=True, progressive=True, subsampling=0 if q >= 90 else 2, **kw)
    elif fmt in ("WEBP", "AVIF", "HEIF"):
        im = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA" if has_alpha(img) else "RGB")
        extra = {"method": 6} if fmt == "WEBP" else {}
        if fmt == "HEIF":
            from ..utils import _ensure_heif
            _ensure_heif()
        im.save(buf, fmt, quality=q, **extra, **kw)
    else:  # PNG
        im = img
        if q < 95:
            colors = 256 if q >= 60 else 128 if q >= 45 else 64
            if im.mode not in ("RGBA", "RGB"):
                im = im.convert("RGBA" if has_alpha(im) else "RGB")
            im = im.quantize(colors=colors, method=Image.Quantize.FASTOCTREE if im.mode == "RGBA"
                             else Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
        im.save(buf, "PNG", optimize=True, **({"icc_profile": icc} if icc else {}))
    return buf.getvalue()


def run_compress_image(job, src: Path):
    before = src.stat().st_size
    with Image.open(src) as probe:
        icc = probe.info.get("icc_profile")
        exif_obj = probe.getexif()
    img = load_image(src)
    fmt_in = image_format_for(src)
    fmt = job["format"]
    if fmt == "keep":
        fmt = fmt_in if fmt_in in ("JPEG", "PNG", "WEBP", "AVIF", "HEIF") else "JPEG"
    exif = None
    if job["keep_meta"] and exif_obj:
        exif_obj[0x0112] = 1
        exif = exif_obj.tobytes()
    max_dim = int(job["max_dim"] or 0)
    if max_dim and max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim), Image.LANCZOS)
    if job["mode"] == "target":
        target = float(job["target_kb"]) * 1024
        data = None
        work = img
        for _ in range(10):
            if fmt == "PNG":
                for q in (100, 80, 50, 40):
                    data = _encode(work, fmt, q, icc, exif)
                    if len(data) <= target:
                        break
            else:
                lo, hi, best = 10, 95, None
                while lo <= hi:
                    mid = (lo + hi) // 2
                    d = _encode(work, fmt, mid, icc, exif)
                    if len(d) <= target:
                        best, lo = d, mid + 1
                    else:
                        hi = mid - 1
                data = best or _encode(work, fmt, 10, icc, exif)
            if len(data) <= target:
                break
            work = work.resize((max(1, int(work.width * 0.85)), max(1, int(work.height * 0.85))), Image.LANCZOS)
        if len(data) > target:
            job.log(f"   Hedefe ulaşılamadı; en küçük hâli {human_size(len(data))}.")
        elif work is not img:
            job.log(f"   Hedef için boyut {work.width}×{work.height} px'e indirildi.")
    else:
        data = _encode(img, fmt, IMG_LEVELS[job["mode"]], icc, exif)
    ext = RASTER_SAVE_EXTS[fmt]
    if fmt == fmt_in and src.suffix.lower() in (".jpeg", ".jpe", ".jfif"):
        ext = src.suffix.lower()
    dst = job.out(src, "_sikistirilmis", ext)
    if len(data) >= before and fmt == fmt_in and not max_dim:
        shutil.copyfile(src, dst)
        job.log(f"   Resim zaten iyi sıkıştırılmış ({human_size(before)}).")
    else:
        dst.write_bytes(data)
        job.log("   " + size_change(before, len(data)))
    return [dst]


register(Tool(
    "compress_image", "Resim Sıkıştır", "compress",
    "JPG, PNG, WEBP ve HEIC resimleri gözle görülür kalite kaybı olmadan küçültür; hedef KB verilebilir.", "🗜️",
    IMAGE_EXTS, run_compress_image, [
        Option("mode", "Sıkıştırma", "choice", "medium", [
            ("low", "Az (en iyi kalite)"), ("medium", "Önerilen"), ("high", "Yüksek"), ("extreme", "En yüksek"),
            ("target", "Hedef boyuta göre (KB)")]),
        Option("target_kb", "Hedef boyut (en fazla)", "int", 200, minimum=5, maximum=100000, suffix=" KB",
               show_if={"mode": "target"}),
        Option("format", "Kayıt biçimi", "choice", "keep",
               [("keep", "Aynı biçimde"), ("JPEG", "JPG"), ("WEBP", "WEBP (en küçük)"), ("PNG", "PNG")]),
        Option("max_dim", "En uzun kenar en fazla (0 = değiştirme)", "int", 0, minimum=0, maximum=20000, suffix=" px"),
        Option("keep_meta", "Çekim bilgilerini (EXIF) koru", "bool", False),
    ], keywords="resim küçült sıkıştır kb jpg png", number=42))


# ------------------------------------------------------------------ 43 PDF siyah-beyaz
def run_grayscale(job, src: Path):
    doc = open_pdf(src)
    before = src.stat().st_size
    if job["shrink"]:
        # Önce küçült, sonra griye çevir (ters sırada resimler bozuluyor)
        try:
            doc.rewrite_images(dpi_threshold=200, dpi_target=150, quality=85)
        except Exception:
            pass
    for i, page in enumerate(doc):
        job.progress(i / doc.page_count, f"Sayfa {i + 1}")
        page.recolor(1)
    dst = job.out(src, "_siyah-beyaz", ".pdf")
    doc.save(str(dst), **SAVE_OPTS)
    doc.close()
    job.log("   " + size_change(before, dst.stat().st_size))
    return [dst]


register(Tool(
    "grayscale_pdf", "PDF'i Siyah-Beyaz Yap", "compress",
    "Tüm renkleri gri tonlamaya çevirir: yazıcıda renkli mürekkep harcanmaz, dosya küçülür.", "🌓",
    PDF_EXTS, run_grayscale, [
        Option("shrink", "Resimleri de küçült (150 DPI)", "bool", True),
    ], keywords="siyah beyaz gri renksiz yazıcı mürekkep", number=43))
