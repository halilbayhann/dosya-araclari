"""Ortak yardımcılar: sayfa aralıkları, PDF/resim açma, renk, boyut, yazı yerleştirme."""
from __future__ import annotations

import io
import re
from functools import lru_cache
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageOps

from .core import ToolError
from .paths import font_file

PDF_EXTS = (".pdf",)
IMAGE_EXTS = (".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp",
              ".heic", ".heif", ".avif", ".ico", ".psd", ".tga")
RASTER_SAVE_EXTS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp", "TIFF": ".tif",
                    "GIF": ".gif", "ICO": ".ico", "AVIF": ".avif", "HEIF": ".heic"}
WORD_EXTS = (".doc", ".docx", ".docm", ".dot", ".dotx", ".rtf", ".odt", ".wpd", ".wps")
EXCEL_EXTS = (".xls", ".xlsx", ".xlsm", ".xlsb", ".csv", ".ods")
PPT_EXTS = (".ppt", ".pptx", ".pptm", ".pps", ".ppsx", ".pot", ".potx", ".odp")

MM = 72 / 25.4
PAGE_SIZES = {
    "A4": (595.28, 841.89),
    "A3": (841.89, 1190.55),
    "A5": (419.53, 595.28),
    "Letter": (612.0, 792.0),
    "Legal": (612.0, 1008.0),
}
PAGE_SIZE_CHOICES = [("A4", "A4"), ("A3", "A3"), ("A5", "A5"), ("Letter", "Letter (ABD)"), ("Legal", "Legal (ABD)")]


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}".replace(".", ",")
        n /= 1024
    return str(n)


def size_change(before: int, after: int) -> str:
    if before <= 0:
        return human_size(after)
    pct = (1 - after / before) * 100
    return f"{human_size(before)} → {human_size(after)} (%{pct:.0f} küçüldü)" if pct >= 0 else \
        f"{human_size(before)} → {human_size(after)}"


def hex_to_rgb(h: str) -> tuple[float, float, float]:
    r, g, b = hex_to_rgb255(h)
    return r / 255, g / 255, b / 255


def hex_to_rgb255(h: str) -> tuple[int, int, int]:
    h = (h or "#000000").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except ValueError:
        return 0, 0, 0


# ---------------------------------------------------------------- sayfa aralıkları
_LAST = ("son", "sonuncu", "n", "end", "last")


def _page_num(tok: str, n: int) -> int:
    return n if tok in _LAST else int(tok)


def parse_page_groups(spec: str | None, n: int) -> list[list[int]]:
    """'1-3, 5, 8-son, tek, çift' → 0 tabanlı sayfa grupları. Boşsa tüm sayfalar."""
    s = (spec or "").strip().lower()
    if s in ("", "tümü", "tumu", "hepsi", "all", "*"):
        return [list(range(n))]
    groups: list[list[int]] = []
    for raw in re.split(r"[,;]+", s):
        tok = raw.replace(" ", "")
        if not tok:
            continue
        if tok in ("tek", "odd"):
            groups.append(list(range(0, n, 2)))
            continue
        if tok in ("çift", "cift", "even"):
            groups.append(list(range(1, n, 2)))
            continue
        m = re.fullmatch(r"(\d+|son|sonuncu|n|end|last)?(-)?(\d+|son|sonuncu|n|end|last)?", tok)
        if not m or tok == "-" or not (m.group(1) or m.group(3)):
            raise ToolError(f"Sayfa aralığı anlaşılamadı: '{raw.strip()}'. Örnek: 1-3, 5, 8-son")
        a, dash, b = m.groups()
        if dash:
            a_num = _page_num(a, n) if a else 1
            b_num = _page_num(b, n) if b else n
        else:
            a_num = b_num = _page_num(a, n)
        for v in (a_num, b_num):
            if v < 1 or v > n:
                raise ToolError(f"Geçersiz sayfa numarası: {v} (belgede {n} sayfa var).")
        step = 1 if a_num <= b_num else -1
        groups.append(list(range(a_num - 1, b_num - 1 + step, step)))
    if not groups:
        raise ToolError("Sayfa seçimi boş.")
    return groups


def parse_pages(spec: str | None, n: int) -> list[int]:
    seen: set[int] = set()
    out: list[int] = []
    for g in parse_page_groups(spec, n):
        for p in g:
            if p not in seen:
                seen.add(p)
                out.append(p)
    return out


# ---------------------------------------------------------------- PDF
def open_pdf(path: Path | str, password: str | None = None) -> fitz.Document:
    doc = fitz.open(str(path))
    if not doc.is_pdf:
        pdf_bytes = doc.convert_to_pdf()
        doc.close()
        doc = fitz.open("pdf", pdf_bytes)
    if doc.needs_pass:
        if password and doc.authenticate(password):
            return doc
        doc.close()
        raise ToolError("Bu PDF şifreli. Önce 'Şifre Kaldır' aracıyla şifresini kaldırın.")
    if doc.page_count == 0:
        doc.close()
        raise ToolError("PDF'te hiç sayfa yok.")
    return doc


def save_pdf(doc: fitz.Document, path: Path, **kw):
    params = dict(garbage=3, deflate=True)
    params.update(kw)
    doc.save(str(path), **params)


# Aynı şekli paylaşan karakterlerde PyMuPDF "geri okuma" tablosuna büyük kodu yazar: boşluk → bölünmez boşluk,
# tire → görünmez tire. Yazı doğru görünür ama kopyalanınca/aranınca bozuk çıkar. Aşağıdaki eşlemeler düzeltilir.
_CHAR_ALIASES = ((0x00A0, 0x0020), (0x00AD, 0x002D), (0x2010, 0x002D), (0x2011, 0x002D), (0x2219, 0x00B7),
                 (0x2215, 0x002F), (0x037E, 0x003B), (0x02C9, 0x00AF), (0x212A, 0x004B), (0x212B, 0x00C5))
_CMAP_HEAD = ("/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n"
              "/CIDSystemInfo <</Registry(Adobe)/Ordering(UCS)/Supplement 0>> def\n"
              "/CMapName /Adobe-Identity-UCS def\n/CMapType 2 def\n"
              "1 begincodespacerange\n<0000> <FFFF>\nendcodespacerange\n")
_CMAP_TAIL = "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend\n"


def _parse_tounicode(s: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for sec in re.finditer(r"beginbfrange(.*?)endbfrange", s, re.S):
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[(.*?)\])", sec.group(1), re.S):
            a, b = int(m.group(1), 16), int(m.group(2), 16)
            if b < a or b - a > 0xFFFF:
                continue
            if m.group(3) is not None:
                base, n = int(m.group(3), 16), len(m.group(3))
                for k in range(b - a + 1):
                    out[a + k] = f"{base + k:0{n}X}"
            else:
                for k, u in enumerate(re.findall(r"<([0-9A-Fa-f]+)>", m.group(4))[: b - a + 1]):
                    out[a + k] = u.upper()
    for sec in re.finditer(r"beginbfchar(.*?)endbfchar", s, re.S):
        for g, u in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", sec.group(1)):
            out[int(g, 16)] = u.upper()
    return out


def fix_text_maps(doc: fitz.Document, pages=None) -> int:
    """Yazı tiplerinin 'geri okuma' (ToUnicode) tablosunda boşluk/tire gibi karakterleri düzeltir.

    Yalnızca tabloda asıl karakter (ör. boşluk) hiç yokken eş şekilli karakter (ör. bölünmez boşluk) varsa
    dokunur; görünüm değişmez. Düzeltilen tablo sayısını döndürür. Hata olursa belgeyi olduğu gibi bırakır."""
    fixed = 0
    seen: set[int] = set()
    try:
        for pno in (range(doc.page_count) if pages is None else pages):
            for f in doc.get_page_fonts(pno):
                if f[2] != "Type0" or f[5] != "Identity-H":
                    continue
                kind, val = doc.xref_get_key(f[0], "ToUnicode")
                if kind != "xref":
                    continue
                tx = int(val.split()[0])
                if tx in seen:
                    continue
                seen.add(tx)
                raw = doc.xref_stream(tx)
                if not raw:
                    continue
                text = raw.decode("latin-1")
                if not re.search(r"<0000>\s*<FFFF>", text, re.I):
                    continue  # iki baytlık kod alanı değilse dokunma
                table = _parse_tounicode(text)
                values = set(table.values())
                changed = False
                for alias, canon in _CHAR_ALIASES:
                    a, c = f"{alias:04X}", f"{canon:04X}"
                    if a in values and c not in values:
                        gid = next(g for g, u in table.items() if u == a)
                        table[gid] = c
                        values.add(c)
                        changed = True
                if not changed:
                    continue
                items = sorted(table.items())
                parts = [_CMAP_HEAD]
                for i in range(0, len(items), 100):
                    chunk = items[i:i + 100]
                    parts.append(f"{len(chunk)} beginbfchar\n" + "".join(f"<{g:04X}> <{u}>\n" for g, u in chunk)
                                 + "endbfchar\n")
                parts.append(_CMAP_TAIL)
                doc.update_stream(tx, "".join(parts).encode("latin-1"), compress=True)
                fixed += 1
    except Exception:
        pass
    return fixed


def upright_copy(doc: fitz.Document, pages: list[int] | None = None) -> fitz.Document:
    """Sayfaların döndürmesini içeriğe işlenmiş bir kopyasını döndürür.

    show_pdf_page sayfanın /Rotate değerini yok sayar; döndürülmüş sayfalar başka bir sayfaya
    yerleştirilmeden önce bu kopyadan geçirilmelidir."""
    out = fitz.open()
    for p in (range(doc.page_count) if pages is None else pages):
        out.insert_pdf(doc, from_page=p, to_page=p)
    for page in out:
        if page.rotation:
            page.remove_rotation()
    return out


def vis_point(page: fitz.Page, x: float, y: float) -> fitz.Point:
    """Görünen (döndürülmüş) sayfa koordinatını PDF koordinatına çevirir."""
    return fitz.Point(x, y) * page.derotation_matrix


def vis_rect(page: fitz.Page, r) -> fitz.Rect:
    return fitz.Rect(r) * page.derotation_matrix


@lru_cache(maxsize=16)
def get_font(key: str = "arial") -> fitz.Font:
    return fitz.Font(fontfile=font_file(key))


def draw_text(page: fitz.Page, x: float, y: float, text: str, size: float = 11, font: str = "arial",
              color: str = "#000000", opacity: float = 1.0, angle: float = 0.0, overlay: bool = True):
    """Görünen koordinatta (x,y = yazının taban çizgisi sol başı) Türkçe uyumlu yazı yazar."""
    f = get_font(font)
    p = vis_point(page, x, y)
    tw = fitz.TextWriter(page.rect)
    tw.append(p, text, font=f, fontsize=size)
    tw.write_text(page, color=hex_to_rgb(color), opacity=opacity, overlay=overlay,
                  morph=(p, fitz.Matrix(page.rotation + angle)))


def text_width(text: str, size: float, font: str = "arial") -> float:
    return get_font(font).text_length(text, fontsize=size)


def text_box(page: fitz.Page, rect, text: str, size: float = 11, font: str = "arial",
             color: str = "#000000", align: int = 0, opacity: float = 1.0) -> float:
    """Görünen koordinatta bir kutuya çok satırlı yazı yerleştirir. Sığmazsa kutuyu büyütür."""
    r = fitz.Rect(rect)
    ff = font_file(font)
    for _ in range(12):
        rc = page.insert_textbox(vis_rect(page, r), text, fontsize=size, fontname="F_" + font,
                                 fontfile=ff, color=hex_to_rgb(color), align=align,
                                 rotate=page.rotation, fill_opacity=opacity)
        if rc >= 0:
            return rc
        r.y1 += -rc + size
    return rc


def anchor_point(page_rect: fitz.Rect, position: str, w: float, h: float, margin: float) -> tuple[float, float]:
    """position: 'tl','tc','tr','ml','mc','mr','bl','bc','br'. Kutunun sol-üst köşesini döndürür."""
    v, hz = position[0], position[1]
    if hz == "l":
        x = page_rect.x0 + margin
    elif hz == "r":
        x = page_rect.x1 - margin - w
    else:
        x = page_rect.x0 + (page_rect.width - w) / 2
    if v == "t":
        y = page_rect.y0 + margin
    elif v == "b":
        y = page_rect.y1 - margin - h
    else:
        y = page_rect.y0 + (page_rect.height - h) / 2
    return x, y


POSITION_CHOICES = [
    ("tl", "Üst sol"), ("tc", "Üst orta"), ("tr", "Üst sağ"),
    ("ml", "Orta sol"), ("mc", "Tam orta"), ("mr", "Orta sağ"),
    ("bl", "Alt sol"), ("bc", "Alt orta"), ("br", "Alt sağ"),
]


# ---------------------------------------------------------------- resim
_heif_ready = False


def _ensure_heif():
    global _heif_ready
    if not _heif_ready:
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except Exception:
            pass
        _heif_ready = True


def load_image(path: Path | str, transpose: bool = True) -> Image.Image:
    _ensure_heif()
    path = Path(path)
    if path.suffix.lower() == ".svg":
        doc = fitz.open(str(path))
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(3, 3), alpha=True)
        img = Image.frombytes("RGBA", (pix.width, pix.height), pix.samples)
        doc.close()
        return img
    img = Image.open(path)
    img.load()
    if transpose:
        img = ImageOps.exif_transpose(img)
    return img


def image_frames(path: Path) -> list[Image.Image]:
    """Çok sayfalı TIFF/GIF için tüm kareleri döndürür."""
    _ensure_heif()
    from PIL import ImageSequence
    img = Image.open(path)
    n = getattr(img, "n_frames", 1)
    if n <= 1 or path.suffix.lower() not in (".tif", ".tiff"):
        return [load_image(path)]
    frames = []
    for fr in ImageSequence.Iterator(img):
        frames.append(ImageOps.exif_transpose(fr.copy()))
    return frames


def flatten_alpha(img: Image.Image, bg: str = "#FFFFFF") -> Image.Image:
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        base = Image.new("RGB", rgba.size, hex_to_rgb255(bg))
        base.paste(rgba, mask=rgba.split()[-1])
        return base
    if img.mode not in ("RGB", "L"):
        return img.convert("RGB")
    return img


def has_alpha(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA", "PA"):
        return img.getchannel("A").getextrema()[0] < 255
    return img.mode == "P" and "transparency" in img.info


def image_format_for(path: Path) -> str:
    ext = path.suffix.lower()
    return {".jpg": "JPEG", ".jpeg": "JPEG", ".jpe": "JPEG", ".jfif": "JPEG", ".png": "PNG",
            ".webp": "WEBP", ".bmp": "BMP", ".tif": "TIFF", ".tiff": "TIFF", ".gif": "GIF",
            ".ico": "ICO", ".avif": "AVIF", ".heic": "HEIF", ".heif": "HEIF"}.get(ext, "PNG")


def save_image(img: Image.Image, path: Path, fmt: str, quality: int = 90, exif: bytes | None = None,
               dpi: tuple[int, int] | None = None, bg: str = "#FFFFFF", optimize: bool = True,
               icc: bytes | None = None):
    _ensure_heif()
    kw: dict = {}
    if fmt in ("JPEG", "BMP"):
        img = flatten_alpha(img, bg)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
    if fmt == "JPEG":
        kw.update(quality=quality, optimize=optimize, progressive=True)
    elif fmt == "PNG":
        kw.update(optimize=optimize)
        if img.mode == "CMYK":
            img = img.convert("RGB")
    elif fmt in ("WEBP", "AVIF", "HEIF"):
        kw.update(quality=quality)
        if fmt == "WEBP":
            kw["method"] = 6
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA" if has_alpha(img) else "RGB")
    elif fmt == "TIFF":
        kw.update(compression="tiff_lzw")
        if img.mode == "P":
            img = img.convert("RGBA" if has_alpha(img) else "RGB")
    elif fmt == "GIF":
        if img.mode not in ("P", "L"):
            img = img.convert("RGBA").quantize(256) if has_alpha(img) else img.convert("RGB").quantize(256)
    elif fmt == "ICO":
        img = img.convert("RGBA")
        side = max(img.size)
        sq = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        sq.paste(img, ((side - img.width) // 2, (side - img.height) // 2))
        img = sq
        kw["sizes"] = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256) if s <= max(side, 16)]
    if exif and fmt in ("JPEG", "WEBP", "PNG", "TIFF", "AVIF", "HEIF"):
        kw["exif"] = exif
    if icc and fmt in ("JPEG", "PNG", "WEBP", "TIFF", "AVIF", "HEIF"):
        kw["icc_profile"] = icc
    if dpi and fmt in ("JPEG", "PNG", "TIFF", "BMP"):
        kw["dpi"] = dpi
    img.save(str(path), fmt, **kw)


def image_to_bytes(img: Image.Image, fmt: str = "PNG", quality: int = 90) -> bytes:
    buf = io.BytesIO()
    if fmt == "JPEG":
        img = flatten_alpha(img)
        img.save(buf, "JPEG", quality=quality, optimize=True)
    else:
        img.save(buf, fmt)
    return buf.getvalue()


def pixmap_to_image(pix: fitz.Pixmap) -> Image.Image:
    mode = {1: "L", 3: "RGB", 4: "RGBA"}.get(pix.n, "RGB")
    if pix.alpha and pix.n == 2:
        mode = "LA"
    return Image.frombytes(mode, (pix.width, pix.height), pix.samples)


def render_page(page: fitz.Page, dpi: int = 150, alpha: bool = False, gray: bool = False) -> Image.Image:
    cs = fitz.csGRAY if gray else fitz.csRGB
    pix = page.get_pixmap(dpi=dpi, alpha=alpha, colorspace=cs)
    return pixmap_to_image(pix)
