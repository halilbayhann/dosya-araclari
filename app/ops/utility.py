"""53-59: Pratik araçlar — QR kod ve barkod oluşturma/okuma, PDF/A (arşiv) dönüştürme.

Kendi ekranı olan üç araç da burada kaydedilir: toplu yeniden adlandırma, yer imi düzenleyici, tarayıcıdan tarama.
QR/barkod işlemleri zxing-cpp kütüphanesiyle, internetsiz yapılır.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from urllib.parse import quote

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont

from ..core import Option, Tool, ToolError, register, safe_name
from ..paths import font_variant
from ..utils import IMAGE_EXTS, PDF_EXTS, fix_text_maps, hex_to_rgb, hex_to_rgb255, load_image, open_pdf, parse_pages

# ====================================================================== QR kod / barkod üretme
LINEAR = {"Code128", "Code39", "EAN13", "EAN8", "ITF", "Codabar", "UPCA"}
SYMBOLS = [("Code128", "Code 128 (harf + rakam; demirbaş, dosya no)"), ("EAN13", "EAN-13 (ürün barkodu, 12-13 rakam)"),
           ("EAN8", "EAN-8 (7-8 rakam)"), ("Code39", "Code 39 (BÜYÜK harf + rakam)"), ("ITF", "ITF (çift sayıda rakam)"),
           ("Codabar", "Codabar (rakam; kan bankası, kütüphane)"), ("DataMatrix", "Data Matrix (karekod)"),
           ("PDF417", "PDF417 (çok satırlı)"), ("Aztec", "Aztec")]


def _zx():
    try:
        import zxingcpp
        return zxingcpp
    except ImportError as e:  # pragma: no cover - paket eksikse anlaşılır mesaj
        raise ToolError("QR/barkod bileşeni (zxing-cpp) bulunamadı.") from e


def code_matrix(text: str, symbol: str, ec: str = ""):
    """Kodun modül matrisini döndürür (True = koyu). Doğrusal barkodlarda tek satırdır."""
    import numpy as np
    z = _zx()
    if not text:
        raise ToolError("Kodun içeriği boş.")
    try:
        bc = z.create_barcode(text, getattr(z, symbol), **({"ec_level": ec} if ec else {}))
        img = np.array(z.write_barcode_to_image(bc, scale=1, add_quiet_zones=False))
    except ToolError:
        raise
    except Exception as e:
        raise ToolError(_code_error(symbol, text, e)) from e
    dark = img < 128
    if symbol in LINEAR:
        dark = dark[:1, :]
    return dark


def _code_error(symbol: str, text: str, e: Exception) -> str:
    hints = {"EAN13": "EAN-13 için 12 ya da 13 rakam girin (son rakam denetim hanesidir).",
             "EAN8": "EAN-8 için 7 ya da 8 rakam girin.", "ITF": "ITF için çift sayıda rakam girin.",
             "Code39": "Code 39 yalnızca BÜYÜK harf, rakam ve - . $ / + % boşluk içerebilir.",
             "Codabar": "Codabar yalnızca rakam ve - $ : / . + içerebilir.", "UPCA": "UPC-A için 11 ya da 12 rakam girin.",
             "Code128": "Code 128 Türkçe harf (ç, ğ, ı, ö, ş, ü) içeremez; QR kod kullanın."}
    if symbol in hints:
        return hints[symbol]
    if len(text.encode("utf-8")) > 1500:
        return "İçerik bu kod türü için çok uzun; kısaltın."
    return f"Kod oluşturulamadı: {e}"


def _caption_font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(font_variant("arial", False, False), size)


def render_code(mat, px: int = 800, dark: str = "#000000", light: str = "#FFFFFF", caption: str = "",
                bar_height: int = 0) -> Image.Image:
    """Matrisi resme çevirir. px: hedef genişlik (sessiz bölge dahil). Doğrusal barkodda bar_height piksel yüksekliktir."""
    import numpy as np
    rows, cols = mat.shape
    linear = rows == 1
    quiet = 10 if linear else 4
    module = max(1, int(px) // (cols + 2 * quiet))
    big = np.kron(mat, np.ones((module, module), dtype=bool))
    if linear:
        big = np.repeat(big[:1, :], max(module * 20, int(bar_height) or module * 40), axis=0)
    h, w = big.shape
    pad = quiet * module
    canvas = np.zeros((h + 2 * pad, w + 2 * pad), dtype=bool)
    canvas[pad:pad + h, pad:pad + w] = big
    rgb = np.where(canvas[..., None], np.array(hex_to_rgb255(dark), dtype=np.uint8),
                   np.array(hex_to_rgb255(light), dtype=np.uint8)).astype(np.uint8)
    img = Image.fromarray(rgb, "RGB")
    if caption.strip():
        lines = [ln for ln in caption.strip().splitlines() if ln.strip()][:3]
        size = max(11, img.width // (16 if linear else 20))
        font = _caption_font(size)
        while size > 9 and max(font.getlength(ln) for ln in lines) > img.width - 2 * module:
            size -= 1
            font = _caption_font(size)
        line_h = int(size * 1.3)
        out = Image.new("RGB", (img.width, img.height + line_h * len(lines) + size // 3), light)
        out.paste(img, (0, 0))
        dr = ImageDraw.Draw(out)
        y = img.height - pad + max(2, pad // 3)
        for ln in lines:
            dr.text(((img.width - font.getlength(ln)) / 2, y), ln, font=font, fill=dark)
            y += line_h
        img = out
    return img


def _runs(row) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(list(row) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def code_to_svg(mat, dark: str, light: str, caption: str, bar_height: int = 0) -> str:
    rows, cols = mat.shape
    linear = rows == 1
    quiet = 10 if linear else 4
    hgt = max(20, bar_height) if linear else rows
    w, h = cols + 2 * quiet, hgt + 2 * quiet
    lines = [ln for ln in caption.strip().splitlines() if ln.strip()][:3]
    fs = max(3.0, w / (16 if linear else 20))
    total_h = h + (fs * 1.3 * len(lines) if lines else 0)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {total_h:.2f}" width="{w * 8}" '
             f'height="{total_h * 8:.0f}" shape-rendering="crispEdges">',
             f'<rect width="{w}" height="{total_h:.2f}" fill="{light}"/>', f'<g fill="{dark}">']
    for r in range(rows):
        for a, b in _runs(mat[r]):
            parts.append(f'<rect x="{a + quiet}" y="{quiet if linear else r + quiet}" width="{b - a}" '
                         f'height="{hgt if linear else 1}"/>')
    parts.append("</g>")
    for i, ln in enumerate(lines):
        txt = ln.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        parts.append(f'<text x="{w / 2}" y="{h - quiet * 0.45 + fs * (1 + 1.3 * i):.2f}" font-family="Arial, sans-serif" '
                     f'font-size="{fs:.2f}" text-anchor="middle" fill="{dark}" shape-rendering="auto">{txt}</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def code_to_pdf(mat, dst: Path, dark: str, light: str, caption: str, width_mm: float = 50.0, bar_height: int = 0):
    rows, cols = mat.shape
    linear = rows == 1
    quiet = 10 if linear else 4
    unit = (width_mm * 72 / 25.4) / (cols + 2 * quiet)  # bir modülün puntosu
    hgt = max(20, bar_height) if linear else rows
    h_units = hgt + 2 * quiet
    lines = [ln for ln in caption.strip().splitlines() if ln.strip()][:3]
    w = (cols + 2 * quiet) * unit
    fs = max(5.0, w / (16 if linear else 20))
    h = h_units * unit + (fs * 1.3 * len(lines) + fs * 0.3 if lines else 0)
    doc = fitz.open()
    page = doc.new_page(width=w, height=h)
    if light.upper() != "#FFFFFF":
        page.draw_rect(page.rect, color=None, fill=hex_to_rgb(light), width=0)
    sh = page.new_shape()
    for r in range(rows):
        for a, b in _runs(mat[r]):
            y0 = quiet * unit if linear else (r + quiet) * unit
            sh.draw_rect(fitz.Rect((a + quiet) * unit, y0, (b + quiet) * unit, y0 + (hgt * unit if linear else unit)))
    sh.finish(color=None, fill=hex_to_rgb(dark), width=0)
    sh.commit()
    if lines:
        font = fitz.Font(fontfile=font_variant("arial", False, False))
        tw = fitz.TextWriter(page.rect)
        y = (h_units - quiet * 0.45) * unit + fs
        for ln in lines:
            size = fs
            if font.text_length(ln, fontsize=size) > w - 2 * unit:
                size *= (w - 2 * unit) / font.text_length(ln, fontsize=size)
            tw.append(((w - font.text_length(ln, fontsize=size)) / 2, y), ln, font=font, fontsize=size)
            y += fs * 1.3
        tw.write_text(page, color=hex_to_rgb(dark))
        doc.subset_fonts()
        fix_text_maps(doc)
    doc.save(str(dst), garbage=3, deflate=True)
    doc.close()


def _wifi_escape(s: str) -> str:
    return re.sub(r'([\\;,:"])', r"\\\1", s or "")


def qr_payload(v: dict) -> str:
    """Seçeneklere göre QR kodun içine yazılacak metni üretir."""
    kind = v.get("kind", "text")
    g = lambda k: str(v.get(k) or "").strip()  # noqa: E731
    if kind == "url":
        u = g("url")
        return u if not u or re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", u) else "https://" + u
    if kind == "wifi":
        if not g("ssid"):
            return ""
        sec = v.get("wifi_sec") or "WPA"
        pw = "" if sec == "nopass" else f"P:{_wifi_escape(g('wifi_pass'))};"
        return f"WIFI:T:{sec};S:{_wifi_escape(g('ssid'))};{pw}{'H:true;' if v.get('wifi_hidden') else ''};"
    if kind == "vcard":
        name = g("v_name")
        if not name:
            return ""
        parts = name.split()
        last, first = (parts[-1], " ".join(parts[:-1])) if len(parts) > 1 else ("", name)
        rows = ["BEGIN:VCARD", "VERSION:3.0", f"N:{last};{first};;;", f"FN:{name}"]
        for key, tmpl in (("v_org", "ORG:{}"), ("v_title", "TITLE:{}"), ("v_phone", "TEL;TYPE=CELL:{}"),
                          ("v_mail", "EMAIL:{}"), ("v_addr", "ADR:;;{};;;;"), ("v_web", "URL:{}")):
            if g(key):
                rows.append(tmpl.format(g(key).replace("\n", " ")))
        rows.append("END:VCARD")
        return "\n".join(rows)
    if kind == "mail":
        if not g("m_to"):
            return ""
        q = "&".join(f"{k}={quote(g(f))}" for k, f in (("subject", "m_subject"), ("body", "m_body")) if g(f))
        return f"mailto:{g('m_to')}" + (f"?{q}" if q else "")
    if kind == "tel":
        return "tel:" + re.sub(r"[^\d+]", "", g("phone")) if g("phone") else ""
    return str(v.get("text") or "").strip()


def _readable(img: Image.Image, text: str) -> bool:
    try:
        return any(r.text == text for r in _zx().read_barcodes(img))
    except Exception:
        return True  # denetim yapılamadıysa engelleme


def _qimage(img: Image.Image):
    from PySide6.QtGui import QImage
    rgba = img.convert("RGBA")
    return QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width * 4, QImage.Format_RGBA8888).copy()


def _save_code(job, mat, img: Image.Image, name: str, caption: str, bar_height: int = 0, payload: str = ""):
    fmt = job["format"]
    base = safe_name(job["name"].strip() or name, 80)
    dst = job.out(None, "", "." + fmt, name=base)
    dark, light = job["color"] or "#000000", job["background"] or "#FFFFFF"
    if fmt == "png":
        img.save(str(dst), "PNG", dpi=(300, 300))
    elif fmt == "svg":
        dst.write_text(code_to_svg(mat, dark, light, caption, bar_height), encoding="utf-8")
    else:
        code_to_pdf(mat, dst, dark, light, caption, float(job["width_mm"] or 50), bar_height)
    if payload and not _readable(img, payload):
        job.log("   ! Seçilen renklerle kod okunamadı. Koyu bir kod rengi ve açık bir zemin seçin.")
    return [dst]


def run_qr(job):
    payload = qr_payload(job.opts)
    if not payload:
        raise ToolError("QR kodun içeriğini yazın.")
    mat = code_matrix(payload, "QRCode", job["ec"])
    caption = str(job["caption"] or "")
    img = render_code(mat, int(job["size"]), job["color"], job["background"], caption)
    job.log(f"   • {mat.shape[0]}×{mat.shape[1]} modül, {len(payload.encode('utf-8'))} bayt içerik")
    return _save_code(job, mat, img, "qr_kod", caption, payload=payload)


def preview_qr(v: dict):
    payload = qr_payload(v)
    if not payload:
        return None, "Önizleme için içeriği yazın."
    mat = code_matrix(payload, "QRCode", v.get("ec") or "M")
    img = render_code(mat, 520, v.get("color") or "#000000", v.get("background") or "#FFFFFF", str(v.get("caption") or ""))
    info = f"{mat.shape[0]}×{mat.shape[1]} modül · {len(payload.encode('utf-8'))} bayt"
    if not _readable(img, payload):
        info += "\nBu renklerle kod okunamıyor: koyu kod rengi, açık zemin seçin."
    return _qimage(img), info


_COMMON_OUT = [
    Option("format", "Dosya biçimi", "choice", "png",
           [("png", "PNG (resim)"), ("svg", "SVG (vektör; baskı için)"), ("pdf", "PDF (vektör)")]),
    Option("width_mm", "PDF'te genişlik", "int", 50, minimum=10, maximum=500, suffix=" mm", show_if={"format": "pdf"}),
    Option("name", "Dosya adı", "text", "", placeholder="Boş bırakılırsa otomatik ad verilir"),
]

register(Tool(
    "qr_create", "QR Kod Oluştur", "utility",
    "Bağlantı, yazı, Wi-Fi ağı, kartvizit, e-posta ya da telefon için QR kod üretir. İnternete bağlanmaz.", "🔳",
    (), run_qr, [
        Option("kind", "İçerik türü", "choice", "url", [
            ("url", "İnternet bağlantısı"), ("text", "Yazı"), ("wifi", "Wi-Fi ağı (okutunca bağlanır)"),
            ("vcard", "Kartvizit (rehbere ekler)"), ("mail", "E-posta"), ("tel", "Telefon numarası")]),
        Option("url", "Bağlantı", "text", "", placeholder="ornek.gov.tr/sayfa", show_if={"kind": "url"}),
        Option("text", "Yazı", "multiline", "", show_if={"kind": "text"}),
        Option("ssid", "Ağ adı (SSID)", "text", "", show_if={"kind": "wifi"}),
        Option("wifi_pass", "Ağ parolası", "text", "", show_if={"kind": "wifi", "wifi_sec": ("WPA", "WEP")}),
        Option("wifi_sec", "Güvenlik", "choice", "WPA", [("WPA", "WPA / WPA2 / WPA3"), ("WEP", "WEP"),
                                                         ("nopass", "Parolasız")], show_if={"kind": "wifi"}),
        Option("wifi_hidden", "Gizli ağ", "bool", False, show_if={"kind": "wifi"}),
        Option("v_name", "Ad Soyad", "text", "", show_if={"kind": "vcard"}),
        Option("v_org", "Kurum", "text", "", show_if={"kind": "vcard"}),
        Option("v_title", "Unvan / görev", "text", "", show_if={"kind": "vcard"}),
        Option("v_phone", "Telefon", "text", "", show_if={"kind": "vcard"}),
        Option("v_mail", "E-posta", "text", "", show_if={"kind": "vcard"}),
        Option("v_addr", "Adres", "text", "", show_if={"kind": "vcard"}),
        Option("v_web", "Web sitesi", "text", "", show_if={"kind": "vcard"}),
        Option("m_to", "Alıcı e-posta", "text", "", show_if={"kind": "mail"}),
        Option("m_subject", "Konu", "text", "", show_if={"kind": "mail"}),
        Option("m_body", "İleti", "multiline", "", show_if={"kind": "mail"}),
        Option("phone", "Telefon numarası", "text", "", placeholder="+90 5xx xxx xx xx", show_if={"kind": "tel"}),
        Option("caption", "Kodun altına yazı", "text", "", placeholder="İsteğe bağlı (ör. Anketi doldurmak için okutun)"),
        Option("size", "Resim genişliği", "int", 800, minimum=120, maximum=6000, suffix=" px",
               show_if={"format": "png"}),
        Option("ec", "Hasara dayanıklılık", "choice", "M",
               [("L", "Düşük (%7) — en küçük kod"), ("M", "Orta (%15)"), ("Q", "Yüksek (%25)"),
                ("H", "En yüksek (%30) — baskıda yıpranacaksa")]),
        Option("color", "Kod rengi", "color", "#000000"),
        Option("background", "Zemin rengi", "color", "#FFFFFF"),
    ] + _COMMON_OUT, batch=False, min_files=0, no_files=True, start_text="QR kodu kaydet", preview=preview_qr,
    keywords="karekod qr kare kod wifi kartvizit link bağlantı vcard", number=53))


def _bar_caption(job_or_v) -> str:
    v = job_or_v
    return str(v.get("text") or "").strip() if v.get("show_text") else ""


def run_barcode(job):
    text = str(job["text"] or "").strip()
    if not text:
        raise ToolError("Barkodun içeriğini yazın.")
    symbol = job["symbol"]
    mat = code_matrix(text, symbol)
    linear = symbol in LINEAR
    caption = _bar_caption(job.opts)
    size = int(job["size"])
    bar_h = int(size * float(job["ratio"]) / 100) if linear else 0
    img = render_code(mat, size, job["color"], job["background"], caption, bar_h)
    # vektör çıktılarda yükseklik modül birimiyle verilir
    module = max(1, size // (mat.shape[1] + 20))
    return _save_code(job, mat, img, "barkod_" + re.sub(r"[^\w-]+", "_", text)[:40], caption,
                      max(20, bar_h // module) if linear else 0, payload=text if symbol not in ("EAN13", "EAN8", "UPCA") else "")


def preview_barcode(v: dict):
    text = str(v.get("text") or "").strip()
    if not text:
        return None, "Önizleme için içeriği yazın."
    symbol = v.get("symbol") or "Code128"
    mat = code_matrix(text, symbol)
    linear = symbol in LINEAR
    img = render_code(mat, 560, v.get("color") or "#000000", v.get("background") or "#FFFFFF", _bar_caption(v),
                      int(560 * float(v.get("ratio") or 30) / 100) if linear else 0)
    return _qimage(img), f"{mat.shape[1]} modül genişlik" if linear else f"{mat.shape[0]}×{mat.shape[1]} modül"


register(Tool(
    "barcode_create", "Barkod Oluştur", "utility",
    "Code 128, EAN-13, Code 39, ITF, Data Matrix ve PDF417 barkodları üretir (demirbaş, dosya, ürün etiketi).", "▥",
    (), run_barcode, [
        Option("symbol", "Barkod türü", "choice", "Code128", SYMBOLS),
        Option("text", "İçerik", "text", "", placeholder="ör. DMB-2026-00042"),
        Option("show_text", "İçeriği barkodun altına yaz", "bool", True),
        Option("size", "Resim genişliği", "int", 800, minimum=120, maximum=6000, suffix=" px",
               show_if={"format": "png"}),
        Option("ratio", "Çubuk yüksekliği (genişliğe oranı)", "int", 30, minimum=8, maximum=100, suffix=" %",
               show_if={"symbol": tuple(LINEAR)}),
        Option("color", "Kod rengi", "color", "#000000"),
        Option("background", "Zemin rengi", "color", "#FFFFFF"),
    ] + _COMMON_OUT, batch=False, min_files=0, no_files=True, start_text="Barkodu kaydet", preview=preview_barcode,
    keywords="barkod barcode code128 ean etiket demirbaş karekod datamatrix", number=54))


# ====================================================================== QR kod / barkod okuma
def read_codes(img: Image.Image) -> list[tuple[str, str]]:
    """Resimdeki kodları döndürür: [(tür, içerik)]."""
    z = _zx()
    if img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    found = z.read_barcodes(img)
    if not found and max(img.size) < 1400:  # küçük resimlerde büyüterek bir daha dene
        found = z.read_barcodes(img.resize((img.width * 2, img.height * 2), Image.LANCZOS))
    out, seen = [], set()
    for r in found:
        key = (str(r.format), r.text)
        if r.text and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def run_read(job):
    rows: list[tuple[str, str, str, str]] = []  # dosya, sayfa, tür, içerik
    n = len(job.files)
    for i, f in enumerate(job.files):
        job.progress(i / n, f.name)
        try:
            if f.suffix.lower() in PDF_EXTS:
                doc = open_pdf(f)
                try:
                    pages = parse_pages(job["pages"], doc.page_count)
                    for k, pno in enumerate(pages):
                        job.progress((i + k / max(1, len(pages))) / n, f"{f.name} — sayfa {pno + 1}")
                        pix = doc[pno].get_pixmap(dpi=int(job["dpi"]), alpha=False)
                        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                        for kind, text in read_codes(img):
                            rows.append((f.name, str(pno + 1), kind, text))
                finally:
                    doc.close()
            else:
                for kind, text in read_codes(load_image(f)):
                    rows.append((f.name, "", kind, text))
        except ToolError as e:
            job.log(f"   ✖ {f.name}: {e}")
        except Exception:
            job.log(f"   ✖ {f.name}: okunamadı")
    if not rows:
        raise ToolError("Hiçbir dosyada QR kod ya da barkod bulunamadı. Kod küçükse daha yüksek çözünürlük seçin; "
                        "fotoğrafsa kodun net ve düz çekildiğinden emin olun.")
    for name, page, kind, text in rows:
        where = f"{name}" + (f" s.{page}" if page else "")
        job.log(f"   • {where} [{kind}] {text if len(text) <= 300 else text[:300] + '…'}")
    first = job.files[0]
    if job["output"] == "csv":
        dst = job.out(first, "_kodlar", ".csv") if n == 1 else job.out(first, "", ".csv", name="okunan_kodlar")
        buf = io.StringIO()
        w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
        w.writerow(["Dosya", "Sayfa", "Tür", "İçerik"])
        w.writerows(rows)
        dst.write_text(buf.getvalue(), encoding="utf-8-sig")
    else:
        dst = job.out(first, "_kodlar", ".txt") if n == 1 else job.out(first, "", ".txt", name="okunan_kodlar")
        lines = []
        for name, page, kind, text in rows:
            lines.append(f"{name}" + (f" — sayfa {page}" if page else "") + f" — {kind}\n{text}\n")
        dst.write_text("\n".join(lines), encoding="utf-8-sig")
    return [dst]


register(Tool(
    "qr_read", "QR Kod / Barkod Oku", "utility",
    "Resimlerdeki ve PDF sayfalarındaki QR kodları ve barkodları okur; içeriklerini liste olarak verir.", "🔍",
    IMAGE_EXTS + PDF_EXTS, run_read, [
        Option("output", "Sonuç dosyası", "choice", "txt", [("txt", "Metin (TXT)"), ("csv", "Excel listesi (CSV)")]),
        Option("pages", "PDF sayfaları", "pages", "", placeholder="Tümü (ör. 1-3, 7)"),
        Option("dpi", "PDF tarama çözünürlüğü", "choice", 200,
               [(150, "150 dpi (hızlı)"), (200, "200 dpi"), (300, "300 dpi (küçük kodlar için)")]),
    ], batch=False, keywords="qr karekod barkod oku çöz tara doğrulama kodu", number=55))


# ====================================================================== PDF/A
PDFA_NOTE = ("Bu araç dosyayı PDF/A-2b kurallarına göre düzenler; ancak resmî bir doğrulayıcı (ör. veraPDF) ile "
             "denetlemez. Belgenin Word/Excel aslı varsa en sağlam yol, o araçlardaki 'PDF/A' seçeneğidir.")
_BAD_ACTIONS = ("/JavaScript", "/Launch", "/Sound", "/Movie", "/ResetForm", "/ImportData", "/Hide", "/SetOCGState",
                "/Rendition", "/Trans", "/GoTo3DView")


def _srgb_profile() -> bytes:
    from PIL import ImageCms
    return ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()


def _missing_fonts(page: fitz.Page) -> list[str]:
    """Sayfada kullanılan ama dosyaya gömülmemiş yazı tipleri."""
    loose = {}
    for f in page.get_fonts(full=True):
        if f[1] == "n/a" and f[2] != "Type3":
            loose[f[3].split("+")[-1]] = True
    if not loose:
        return []
    used = set()
    try:
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln.get("spans", []):
                    if sp.get("text", "").strip():
                        used.add(sp.get("font", ""))
    except Exception:
        return sorted(loose)
    return sorted(n for n in loose if n in used or any(n in u or u in n for u in used if u))


def run_pdfa(job, src: Path):
    import pikepdf
    from pikepdf import Array, Dictionary, Name, String
    doc = open_pdf(src)
    notes: list[str] = []
    try:
        # 1) yazı tipleri gömülü mü
        bad_pages: dict[int, list[str]] = {}
        for i, page in enumerate(doc):
            job.progress(0.35 * i / doc.page_count, "Yazı tipleri denetleniyor…")
            miss = _missing_fonts(page)
            if miss:
                bad_pages[i] = miss
        if bad_pages:
            names = sorted({n for v in bad_pages.values() for n in v})
            if job["fonts"] != "raster":
                raise ToolError(
                    f"Bu PDF'te dosyaya gömülmemiş yazı tipleri var ({', '.join(names[:4])}"
                    f"{'…' if len(names) > 4 else ''}; {len(bad_pages)} sayfa). PDF/A için bütün yazı tipleri gömülü "
                    "olmalıdır. Belgenin Word/Excel aslı varsa oradaki 'PDF/A' seçeneğini kullanın; yoksa bu araçta "
                    "'O sayfaları resme çevir' seçeneğini açın.")
            dpi = int(job["dpi"])
            for i in sorted(bad_pages):
                page = doc[i]
                rect = page.rect
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                data = pix.tobytes("jpg", jpg_quality=88)
                doc.delete_page(i)
                newp = doc.new_page(i, width=rect.width, height=rect.height)
                newp.insert_image(newp.rect, stream=data)
            notes.append(f"{len(bad_pages)} sayfa resme çevrildi (gömülü olmayan yazı tipi: {', '.join(names[:3])}); "
                         "bu sayfalarda yazı seçilemez.")
        # 2) açıklamalar: görünüm akışı ve yazdırma bayrağı
        fixed_annots = 0
        for page in doc:
            for annot in page.annots() or []:
                try:
                    if doc.xref_get_key(annot.xref, "AP")[0] == "null":
                        annot.update()
                        fixed_annots += 1
                    flags = (annot.flags | fitz.PDF_ANNOT_IS_PRINT) & ~(fitz.PDF_ANNOT_IS_HIDDEN
                                                                        | fitz.PDF_ANNOT_IS_INVISIBLE
                                                                        | fitz.PDF_ANNOT_IS_NO_VIEW)
                    if flags != annot.flags:
                        annot.set_flags(flags)
                except Exception:
                    pass
            for w in page.widgets() or []:
                try:
                    w.update()
                except Exception:
                    pass
        if fixed_annots:
            notes.append(f"{fixed_annots} açıklamanın görünümü yeniden oluşturuldu.")
        cmyk = any(img[5] == "DeviceCMYK" for page in doc for img in page.get_images(full=True))
        data = doc.tobytes(garbage=3, deflate=True)
    finally:
        doc.close()
    job.progress(0.6, "PDF/A bilgileri yazılıyor…")
    pdf = pikepdf.open(io.BytesIO(data))
    try:
        root = pdf.Root
        removed = 0
        names = root.get("/Names")
        if names is not None:
            if "/JavaScript" in names:
                del names["/JavaScript"]
                removed += 1
            if job["attachments"] and "/EmbeddedFiles" in names:
                del names["/EmbeddedFiles"]
                notes.append("Ekli dosyalar kaldırıldı.")
        for key in ("/AA", "/OpenAction"):
            if key in root:
                act = root[key]
                if key == "/AA" or (isinstance(act, Dictionary) and str(act.get("/S", "")) in _BAD_ACTIONS):
                    del root[key]
                    removed += 1
        form = root.get("/AcroForm")
        if form is not None:
            for key in ("/XFA", "/NeedAppearances"):
                if key in form:
                    del form[key]
        for page in pdf.pages:
            if "/AA" in page.obj:
                del page.obj["/AA"]
                removed += 1
            for annot in page.get("/Annots", []) or []:
                try:
                    if "/AA" in annot:
                        del annot["/AA"]
                        removed += 1
                    act = annot.get("/A")
                    if act is not None and str(act.get("/S", "")) in _BAD_ACTIONS:
                        del annot["/A"]
                        removed += 1
                except Exception:
                    pass
        if removed:
            notes.append(f"{removed} betik/otomatik eylem kaldırıldı.")
        # renk profili (çıktı amacı)
        icc = pdf.make_stream(_srgb_profile())
        icc["/N"] = 3
        intent = Dictionary(Type=Name.OutputIntent, S=Name.GTS_PDFA1,
                            OutputConditionIdentifier=String("sRGB IEC61966-2.1"), Info=String("sRGB IEC61966-2.1"),
                            DestOutputProfile=icc)
        root["/OutputIntents"] = Array([pdf.make_indirect(intent)])
        # kimlik bilgisi (XMP) — belge bilgileriyle eşitlenir
        with pdf.open_metadata(set_pikepdf_as_editor=False, update_docinfo=True) as meta:
            try:
                meta.load_from_docinfo(pdf.docinfo)
            except Exception:
                pass
            title = str(job["title"] or "").strip()
            if title:
                meta["dc:title"] = title
            elif not meta.get("dc:title"):
                meta["dc:title"] = src.stem
            meta["pdfaid:part"] = "2"
            meta["pdfaid:conformance"] = "B"
        dst = job.out(src, "_pdfa", ".pdf")
        pdf.save(str(dst), min_version="1.7", object_stream_mode=pikepdf.ObjectStreamMode.generate)
    finally:
        pdf.close()
    if cmyk:
        notes.append("Uyarı: belgede CMYK renkli resim var; katı doğrulayıcılar bunu kusur sayabilir.")
    for n in notes:
        job.log("   • " + n)
    job.log("   • PDF/A-2b bilgileri ve sRGB renk profili eklendi. Resmî doğrulama yapılmadı.")
    return [dst]


register(Tool(
    "pdfa", "PDF/A'ya Dönüştür (arşiv)", "security",
    "PDF'i uzun süreli arşiv biçimi PDF/A-2b'ye uygun hâle getirir: renk profili ve kimlik bilgisi ekler, "
    "betikleri kaldırır, yazı tiplerini denetler.", "🗄",
    PDF_EXTS, run_pdfa, [
        Option("fonts", "Gömülü olmayan yazı tipi bulunursa", "choice", "stop",
               [("stop", "Dur ve bildir (önerilir)"), ("raster", "O sayfaları resme çevir (yazı seçilemez olur)")]),
        Option("dpi", "Resme çevirme çözünürlüğü", "choice", 200, [(150, "150 dpi"), (200, "200 dpi"), (300, "300 dpi")],
               show_if={"fonts": "raster"}),
        Option("attachments", "PDF'e iliştirilmiş dosyaları kaldır", "bool", True,
               help="PDF/A-2 yalnızca PDF/A biçimindeki ekleri kabul eder."),
        Option("title", "Belge başlığı", "text", "", placeholder="Boşsa mevcut başlık ya da dosya adı kullanılır"),
    ], note=PDFA_NOTE, keywords="pdf/a pdfa arşiv ebys uzun süreli saklama iso 19005", number=56))


# ====================================================================== kendi ekranı olan araçlar
register(Tool(
    "batch_rename", "Toplu Yeniden Adlandır", "utility",
    "Çok sayıda dosyayı tek seferde adlandırır: sıra numarası, tarih, bul-değiştir, büyük/küçük harf. "
    "Sonucu önceden görürsünüz; işlem geri alınabilir.", "✏",
    ("*",), None, custom="rename", keywords="ad değiştir isim sıra numara rename toplu", number=57))

register(Tool(
    "bookmarks", "Yer İmi (İçindekiler) Düzenle", "edit",
    "PDF'in yer imlerini (içindekiler) ekler, siler, sıralar; başlıkları otomatik bulur.", "🔖",
    PDF_EXTS, None, custom="bookmarks", max_files=1,
    keywords="yer imi içindekiler bookmark outline başlık bölüm", number=58))

register(Tool(
    "scan_to_pdf", "Tarayıcıdan PDF'ye Tara", "to_pdf",
    "Bağlı tarayıcıdan sayfaları tarar, sıralar ve tek PDF olarak kaydeder (isteğe bağlı OCR ile aranabilir).", "🖨",
    (), None, custom="scan", min_files=0, no_files=True,
    keywords="tarayıcı scanner tara wia tarama belge besleyici adf", number=59))
