"""44-48: Fotoğraf boyutlandırma, kırpma, döndürme, filigran, EXIF/konum silme."""
from __future__ import annotations

import io
import math
import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

from ..core import Option, Tool, ToolError, register
from ..paths import FONT_CHOICES, font_file
from ..utils import (IMAGE_EXTS, POSITION_CHOICES, RASTER_SAVE_EXTS, hex_to_rgb255, image_format_for, load_image,
                     save_image)

OUT_FORMAT = Option("out_format", "Kayıt biçimi", "choice", "keep",
                    [("keep", "Aynı biçimde"), ("JPEG", "JPG"), ("PNG", "PNG"), ("WEBP", "WEBP")])
QUALITY = Option("quality", "Kalite", "int", 92, minimum=30, maximum=100, suffix=" %")
WRITABLE = ("JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF", "AVIF", "HEIF", "ICO")


def _meta(src: Path):
    try:
        with Image.open(src) as probe:
            ex = probe.getexif()
            icc = probe.info.get("icc_profile")
            if ex:
                ex[0x0112] = 1
                return ex.tobytes(), icc
            return None, icc
    except Exception:
        return None, None


def _save_like(job, src: Path, img: Image.Image, suffix: str, dpi=None) -> Path:
    fmt = job["out_format"] or "keep"
    if fmt == "keep":
        fmt = image_format_for(src)
        if fmt not in WRITABLE:
            fmt = "PNG"
    ext = RASTER_SAVE_EXTS[fmt]
    if fmt == image_format_for(src) and src.suffix.lower() in (".jpeg", ".jpe", ".jfif", ".tiff"):
        ext = src.suffix.lower()
    exif, icc = _meta(src)
    dst = job.out(src, suffix, ext)
    save_image(img, dst, fmt, quality=int(job["quality"] or 92), exif=exif, icc=icc, dpi=dpi)
    return dst


# ------------------------------------------------------------------ 44 Boyutlandır
PRESETS = {
    "vesikalik": (413, 531, "fill", 300, "Vesikalık 35×45 mm (300 DPI)"),
    "biyometrik": (591, 709, "fill", 300, "Biyometrik 50×60 mm (300 DPI)"),
    "email": (1280, 1280, "fit", None, "E-posta / WhatsApp (en fazla 1280 px)"),
    "hd": (1920, 1080, "fit", None, "Full HD (1920×1080'e sığdır)"),
    "4k": (3840, 2160, "fit", None, "4K (3840×2160'a sığdır)"),
    "ig_square": (1080, 1080, "fill", None, "Instagram kare 1080×1080"),
    "ig_portrait": (1080, 1350, "fill", None, "Instagram dikey 1080×1350"),
    "story": (1080, 1920, "fill", None, "Hikâye / Reels 1080×1920"),
    "youtube": (1280, 720, "fill", None, "YouTube kapak 1280×720"),
    "profile": (400, 400, "fill", None, "Profil fotoğrafı 400×400"),
    "a4_300": (2480, 3508, "fit", 300, "A4 baskı (300 DPI)"),
}


def _resize(img: Image.Image, w: int, h: int, how: str, bg: str) -> Image.Image:
    if how == "stretch":
        return img.resize((w, h), Image.LANCZOS)
    if how == "fill":
        return ImageOps.fit(img, (w, h), Image.LANCZOS, centering=(0.5, 0.4))
    if how == "pad":
        fitted = ImageOps.contain(img, (w, h), Image.LANCZOS)
        mode = "RGBA" if fitted.mode in ("RGBA", "LA", "P") else "RGB"
        canvas = Image.new(mode, (w, h), hex_to_rgb255(bg) + ((255,) if mode == "RGBA" else ()))
        canvas.paste(fitted, ((w - fitted.width) // 2, (h - fitted.height) // 2),
                     fitted if fitted.mode == "RGBA" else None)
        return canvas
    return ImageOps.contain(img, (w, h), Image.LANCZOS)  # fit


def run_resize(job, src: Path):
    img = load_image(src)
    W, H = img.size
    mode = job["mode"]
    dpi = None
    if mode == "percent":
        s = float(job["percent"]) / 100
        new = img.resize((max(1, round(W * s)), max(1, round(H * s))), Image.LANCZOS)
    elif mode == "width":
        w = int(job["width"])
        new = img.resize((w, max(1, round(H * w / W))), Image.LANCZOS)
    elif mode == "height":
        h = int(job["height"])
        new = img.resize((max(1, round(W * h / H)), h), Image.LANCZOS)
    elif mode == "box":
        new = _resize(img, int(job["width"]), int(job["height"]), job["how"], job["bg"])
    else:
        w, h, how, dpi_v, _ = PRESETS[job["preset"]]
        if how == "fit" and h != w and (W < H) != (w < h):
            w, h = h, w  # dikey fotoğraf için kutuyu çevir
        new = _resize(img, w, h, how, job["bg"])
        dpi = (dpi_v, dpi_v) if dpi_v else None
    if job["only_shrink"] and (new.width > W or new.height > H) and mode != "preset":
        job.log("   Resim zaten istenen boyuttan küçük; büyütülmedi.")
        new = img
    dst = _save_like(job, src, new, f"_{new.width}x{new.height}", dpi)
    job.log(f"   {W}×{H} → {new.width}×{new.height} px")
    return [dst]


register(Tool(
    "resize_image", "Fotoğraf Boyutlandır", "photo",
    "Piksel, yüzde ya da hazır ölçülerle (vesikalık, Instagram, e-posta…) toplu yeniden boyutlandırır.", "📐",
    IMAGE_EXTS, run_resize, [
        Option("mode", "Yöntem", "choice", "percent", [
            ("percent", "Yüzde olarak"), ("width", "Genişlik ver (oran korunur)"), ("height", "Yükseklik ver (oran korunur)"),
            ("box", "Genişlik × yükseklik"), ("preset", "Hazır ölçüler")]),
        Option("percent", "Yeni boyut", "int", 50, minimum=1, maximum=1000, suffix=" %", show_if={"mode": "percent"}),
        Option("width", "Genişlik", "int", 1280, minimum=1, maximum=30000, suffix=" px", show_if={"mode": ("width", "box")}),
        Option("height", "Yükseklik", "int", 720, minimum=1, maximum=30000, suffix=" px", show_if={"mode": ("height", "box")}),
        Option("how", "Oran farklıysa", "choice", "fit", [
            ("fit", "İçine sığdır (oran korunur)"), ("fill", "Doldur ve taşanı kırp"),
            ("pad", "Sığdır ve boşlukları renkle doldur"), ("stretch", "Uzat (oran bozulur)")], show_if={"mode": "box"}),
        Option("preset", "Hazır ölçü", "choice", "vesikalik", [(k, v[4]) for k, v in PRESETS.items()],
               show_if={"mode": "preset"}),
        Option("bg", "Boşluk rengi", "color", "#FFFFFF", show_if={"how": "pad", "mode": "box"}),
        Option("only_shrink", "Küçük resimleri büyütme", "bool", True),
        OUT_FORMAT, QUALITY,
    ], keywords="boyut küçült büyüt piksel vesikalık instagram resize", number=44))


# ------------------------------------------------------------------ 45 Kırp
RATIOS = [("1:1", "Kare 1:1"), ("4:3", "4:3"), ("3:4", "3:4 (dikey)"), ("16:9", "16:9 (geniş)"), ("9:16", "9:16 (hikâye)"),
          ("3:2", "3:2"), ("2:3", "2:3 (dikey)"), ("4:5", "4:5 (Instagram dikey)"), ("35:45", "Vesikalık 35:45")]


def _trim_borders(img: Image.Image, tolerance: int = 18) -> Image.Image:
    rgb = img.convert("RGB")
    bg = Image.new("RGB", rgb.size, rgb.getpixel((0, 0)))
    diff = ImageChops.difference(rgb, bg).convert("L").point(lambda v: 255 if v > tolerance else 0)
    bb = diff.getbbox()
    return img.crop(bb) if bb else img


def run_crop_image(job, src: Path):
    img = load_image(src)
    W, H = img.size
    mode = job["mode"]
    if mode == "ratio":
        a, b = (int(x) for x in job["ratio"].split(":"))
        target = a / b
        if W / H > target:
            w, h = round(H * target), H
        else:
            w, h = W, round(W / target)
        anchor = job["anchor"]
        x = {"l": 0, "c": (W - w) // 2, "r": W - w}[anchor[1]]
        y = {"t": 0, "m": (H - h) // 2, "b": H - h}[anchor[0]]
        box = (x, y, x + w, y + h)
    elif mode == "margins":
        unit = job["unit"]
        f = (lambda v, total: round(total * v / 100)) if unit == "percent" else (lambda v, total: int(v))
        box = (f(job["left"], W), f(job["top"], H), W - f(job["right"], W), H - f(job["bottom"], H))
    elif mode == "trim":
        new = _trim_borders(img)
        if new.size == img.size:
            job.log("   Kırpılacak düz renkli kenar bulunamadı.")
        return [_save_like(job, src, new, "_kirpilmis")]
    else:
        reg = job["region"]
        if not reg:
            raise ToolError("Önizlemede kırpılacak alanı seçin.")
        box = (round(reg[0] * W), round(reg[1] * H), round(reg[2] * W), round(reg[3] * H))
    if box[2] - box[0] < 2 or box[3] - box[1] < 2:
        raise ToolError("Kırpma alanı çok küçük.")
    new = img.crop(box)
    dst = _save_like(job, src, new, "_kirpilmis")
    job.log(f"   {W}×{H} → {new.width}×{new.height} px")
    return [dst]


register(Tool(
    "crop_image", "Fotoğraf Kırp", "photo", "Fotoğrafları orana göre, kenarlardan ya da önizlemede seçerek kırpar.", "✂️",
    IMAGE_EXTS, run_crop_image, [
        Option("mode", "Kırpma şekli", "choice", "ratio", [
            ("ratio", "En-boy oranına göre"), ("region", "Önizlemede alan seçerek"), ("margins", "Kenarlardan"),
            ("trim", "Düz renkli kenarları otomatik kırp")]),
        Option("ratio", "Oran", "choice", "1:1", RATIOS, show_if={"mode": "ratio"}),
        Option("anchor", "Hangi bölüm kalsın", "choice", "mc", [
            ("mc", "Orta"), ("tc", "Üst"), ("bc", "Alt"), ("ml", "Sol"), ("mr", "Sağ")], show_if={"mode": "ratio"}),
        Option("region", "Kırpılacak alan", "region", None, show_if={"mode": "region"}),
        Option("unit", "Birim", "choice", "percent", [("percent", "Yüzde"), ("px", "Piksel")], show_if={"mode": "margins"}),
        Option("top", "Üstten", "float", 5, minimum=0, maximum=20000, show_if={"mode": "margins"}),
        Option("bottom", "Alttan", "float", 5, minimum=0, maximum=20000, show_if={"mode": "margins"}),
        Option("left", "Soldan", "float", 5, minimum=0, maximum=20000, show_if={"mode": "margins"}),
        Option("right", "Sağdan", "float", 5, minimum=0, maximum=20000, show_if={"mode": "margins"}),
        OUT_FORMAT, QUALITY,
    ], keywords="kırp oran kare crop", number=45))


# ------------------------------------------------------------------ 46 Döndür / çevir
def run_rotate_image(job, src: Path):
    img = load_image(src, transpose=True)
    action = job["action"]
    if action == "auto":
        with Image.open(src) as probe:
            orient = probe.getexif().get(0x0112, 1)
        if orient in (None, 1):
            job.log("   Fotoğrafın yönü zaten doğru.")
            return []
        new = img
    else:
        new = {
            "r90": lambda i: i.transpose(Image.ROTATE_270),
            "l90": lambda i: i.transpose(Image.ROTATE_90),
            "180": lambda i: i.transpose(Image.ROTATE_180),
            "fh": lambda i: i.transpose(Image.FLIP_LEFT_RIGHT),
            "fv": lambda i: i.transpose(Image.FLIP_TOP_BOTTOM),
        }[action](img)
    return [_save_like(job, src, new, "_dondurulmus")]


register(Tool(
    "rotate_image", "Fotoğraf Döndür / Çevir", "photo",
    "Fotoğrafları döndürür, aynalar; telefondan yan gelen fotoğrafları otomatik düzeltir.", "🔃",
    IMAGE_EXTS, run_rotate_image, [
        Option("action", "İşlem", "choice", "r90", [
            ("r90", "Sağa 90°"), ("l90", "Sola 90°"), ("180", "180°"), ("fh", "Yatay aynala"), ("fv", "Dikey aynala"),
            ("auto", "Yan/ters çıkanları otomatik düzelt")]),
        OUT_FORMAT, Option("quality", "Kalite", "int", 95, minimum=30, maximum=100, suffix=" %"),
    ], keywords="döndür çevir ayna yan ters", number=46))


# ------------------------------------------------------------------ 47 Fotoğrafa filigran
def run_image_watermark(job, src: Path):
    base = load_image(src).convert("RGBA")
    W, H = base.size
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    opacity = int(job["opacity"]) / 100
    if job["type"] == "text":
        text = job["text"] or "©"
        size = max(8, int(W * float(job["size"]) / 100 / max(1, len(text)) * 1.8))
        font = ImageFont.truetype(font_file(job["font"]), size)
        bbox = font.getbbox(text)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        stamp = Image.new("RGBA", (tw + size, th + size), (0, 0, 0, 0))
        d = ImageDraw.Draw(stamp)
        r, g, b = hex_to_rgb255(job["color"])
        if job["shadow"]:
            d.text((size // 2 - bbox[0] + max(1, size // 25), size // 2 - bbox[1] + max(1, size // 25)), text,
                   font=font, fill=(0, 0, 0, int(160 * opacity)))
        d.text((size // 2 - bbox[0], size // 2 - bbox[1]), text, font=font, fill=(r, g, b, int(255 * opacity)))
        angle = int(job["angle"])
        if angle:
            stamp = stamp.rotate(angle, expand=True, resample=Image.BICUBIC)
    else:
        f = Path(job["image"] or "")
        if not f.is_file():
            raise ToolError("Logo olarak kullanılacak resmi seçin.")
        stamp = load_image(f).convert("RGBA")
        w = max(1, int(W * float(job["logo_scale"]) / 100))
        stamp = stamp.resize((w, max(1, int(stamp.height * w / stamp.width))), Image.LANCZOS)
        if opacity < 1:
            stamp.putalpha(stamp.getchannel("A").point(lambda a: int(a * opacity)))
    margin = int(min(W, H) * 0.03)
    pos = job["position"]
    if pos == "tile":
        sx, sy = int(stamp.width * 1.5) + 1, int(stamp.height * 2.2) + 1
        for yy, y in enumerate(range(-stamp.height // 2, H, sy)):
            off = (sx // 2) if yy % 2 else 0
            for x in range(-stamp.width // 2 + off, W, sx):
                layer.paste(stamp, (x, y), stamp)
    else:
        v, h = pos[0], pos[1]
        x = {"l": margin, "c": (W - stamp.width) // 2, "r": W - stamp.width - margin}[h]
        y = {"t": margin, "m": (H - stamp.height) // 2, "b": H - stamp.height - margin}[v]
        layer.paste(stamp, (x, y), stamp)
    out = Image.alpha_composite(base, layer)
    src_img = load_image(src)
    if src_img.mode not in ("RGBA", "LA", "P"):
        out = out.convert("RGB")
    return [_save_like(job, src, out, "_filigranli")]


register(Tool(
    "watermark_image", "Fotoğrafa Filigran / Yazı", "photo",
    "Fotoğraflara telif yazısı, imza ya da logo ekler; toplu olarak.", "💧", IMAGE_EXTS, run_image_watermark, [
        Option("type", "Tür", "choice", "text", [("text", "Yazı"), ("image", "Logo / resim")]),
        Option("text", "Yazı", "text", "© ", show_if={"type": "text"}),
        Option("image", "Logo dosyası", "file", "", file_filter="Resimler (*.png *.jpg *.jpeg *.webp)",
               show_if={"type": "image"}),
        Option("position", "Konum", "choice", "br", POSITION_CHOICES + [("tile", "Tüm resme döşe")]),
        Option("size", "Yazı genişliği (resmin yüzdesi)", "int", 30, minimum=3, maximum=100, suffix=" %",
               show_if={"type": "text"}),
        Option("logo_scale", "Logo genişliği (resmin yüzdesi)", "int", 20, minimum=2, maximum=100, suffix=" %",
               show_if={"type": "image"}),
        Option("font", "Yazı tipi", "choice", "arial_bold", FONT_CHOICES, show_if={"type": "text"}),
        Option("color", "Renk", "color", "#FFFFFF", show_if={"type": "text"}),
        Option("angle", "Açı", "int", 0, minimum=-90, maximum=90, suffix="°", show_if={"type": "text"}),
        Option("shadow", "Gölge ekle (her zeminde okunur)", "bool", True, show_if={"type": "text"}),
        Option("opacity", "Opaklık", "int", 70, minimum=5, maximum=100, suffix=" %"),
        OUT_FORMAT, QUALITY,
    ], keywords="filigran logo telif yazı damga", number=47))


# ------------------------------------------------------------------ 48 EXIF / konum sil
def _jpeg_strip(data: bytes, mode: str) -> tuple[bytes, list[str]]:
    """JPEG'i yeniden sıkıştırmadan (kayıpsız) meta veri bölümlerini çıkarır."""
    if data[:2] != b"\xff\xd8":
        raise ToolError("Dosya geçerli bir JPEG değil.")
    removed: list[str] = []
    new_exif = None
    if mode == "gps":
        with Image.open(io.BytesIO(data)) as im:
            ex = im.getexif()
            ex.get_ifd(0x8769)  # çekim bilgileri alt bölümünü yükle ki korunabilsin
            if 0x8825 in ex:
                del ex[0x8825]
                removed.append("konum (GPS)")
            new_exif = ex.tobytes() if len(ex) else None
    else:
        with Image.open(io.BytesIO(data)) as im:
            orient = im.getexif().get(0x0112, 1)
        if orient and orient != 1:
            ex = Image.Exif()
            ex[0x0112] = orient
            new_exif = ex.tobytes()
    # Tarama verisinden (SOS) önceki bölümleri ayır
    segments: list[tuple[int, bytes]] = []
    tail = b""
    i = 2
    while i < len(data) - 1:
        if data[i] != 0xFF:
            tail = data[i:]
            break
        marker = data[i + 1]
        if marker == 0xFF:
            i += 1
            continue
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            segments.append((marker, data[i:i + 2]))
            i += 2
            continue
        if marker == 0xDA:
            tail = data[i:]
            break
        length = int.from_bytes(data[i + 2:i + 4], "big")
        segments.append((marker, data[i:i + 2 + length]))
        i += 2 + length
    kept: list[bytes] = []
    for marker, seg in segments:
        payload = seg[4:]
        if marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            if mode == "all":
                removed.append("EXIF")
            continue
        if marker == 0xE1 and payload.startswith(b"http://ns.adobe.com/xap/1.0/"):
            removed.append("XMP")
            continue
        if marker == 0xED:
            removed.append("IPTC")
            continue
        if marker == 0xFE and mode == "all":
            removed.append("yorum")
            continue
        kept.append(seg)
    if new_exif:
        body = new_exif if new_exif.startswith(b"Exif\x00\x00") else b"Exif\x00\x00" + new_exif
        app1 = b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body
        at = 1 if segments and segments[0][0] == 0xE0 and kept and kept[0] == segments[0][1] else 0
        kept.insert(at, app1)
    return b"\xff\xd8" + b"".join(kept) + tail, removed


def run_strip_meta(job, src: Path):
    mode = job["mode"]
    fmt = image_format_for(src)
    if fmt == "JPEG":
        data, removed = _jpeg_strip(src.read_bytes(), mode)
        dst = job.out(src, "_temiz", src.suffix.lower())
        dst.write_bytes(data)
    else:
        img = load_image(src, transpose=True)
        with Image.open(src) as probe:
            ex = probe.getexif()
            icc = probe.info.get("icc_profile")
        removed = []
        exif = None
        if mode == "gps":
            if 0x8825 in ex:
                del ex[0x8825]
                removed.append("konum (GPS)")
            ex[0x0112] = 1
            exif = ex.tobytes()
        elif ex:
            removed.append("EXIF")
        if img.info.get("xmp") or img.info.get("XML:com.adobe.xmp"):
            removed.append("XMP")
        save_fmt = fmt if fmt in ("PNG", "WEBP", "TIFF", "BMP", "GIF", "AVIF", "HEIF") else "PNG"
        target = img.copy()
        target.info = {k: img.info[k] for k in ("transparency",) if k in img.info}
        dst = job.out(src, "_temiz", RASTER_SAVE_EXTS[save_fmt])
        save_image(target, dst, save_fmt, quality=95, exif=exif, icc=icc)
    job.log("   Silinen: " + (", ".join(dict.fromkeys(removed)) if removed else "silinecek bilgi yoktu"))
    return [dst]


register(Tool(
    "strip_metadata", "Konum ve EXIF Bilgisini Sil", "photo",
    "Fotoğraflardaki konum (GPS), cihaz ve çekim bilgilerini siler; JPG'de kalite kaybı olmaz.", "🛡️",
    IMAGE_EXTS, run_strip_meta, [
        Option("mode", "Ne silinsin", "choice", "all", [
            ("all", "Tüm bilgiler (cihaz, tarih, konum…)"), ("gps", "Yalnızca konum bilgisi")]),
    ], keywords="exif konum gps gizlilik meta", number=48,
    note="Fotoğrafın yönü korunur; yan dönmüş görünmez."))
