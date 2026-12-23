"""Tarayıcıdan tarama (Windows WIA) ve taranan sayfalardan PDF üretme. Arayüzden bağımsızdır.

WIA, Windows'un tarayıcılarla konuşma yoludur; sürücüsü kurulu her tarayıcı ve çok işlevli yazıcı bu yolla görünür.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
from PIL import Image

FORMAT_BMP = "{B96B3CAB-0728-11D3-9D7B-0000F81EF32E}"
SOURCES = [("flatbed", "Cam (tek sayfa)"), ("feeder", "Belge besleyici (çok sayfa)"),
           ("duplex", "Belge besleyici — çift yüz")]
MODES = [("color", "Renkli"), ("gray", "Gri tonlu"), ("bw", "Siyah-beyaz (yazı)")]
DPIS = [150, 200, 300, 600]
_SOURCE_CODE = {"flatbed": 2, "feeder": 1, "duplex": 5}  # WIA_DPS_DOCUMENT_HANDLING_SELECT
_MODE_CODE = {"color": 1, "gray": 2, "bw": 4}  # WIA_IPS_CUR_INTENT
PAPER_EMPTY = 0x80210003
ERRORS = {
    0x80210001: "Tarayıcı genel bir hata bildirdi.",
    0x80210002: "Kâğıt sıkıştı.",
    0x80210003: "Belge besleyicide kâğıt yok.",
    0x80210004: "Belge besleyicide sorun var.",
    0x80210005: "Tarayıcı kapalı ya da bağlı değil.",
    0x80210006: "Tarayıcı şu anda meşgul; biraz sonra yeniden deneyin.",
    0x80210007: "Tarayıcı ısınıyor; biraz sonra yeniden deneyin.",
    0x80210008: "Tarayıcıda kullanıcı müdahalesi gerekiyor (aygıtın ekranına bakın).",
    0x80210009: "Tarayıcı kilitli (taşıma kilidini açın).",
    0x8021000A: "Tarayıcının sürücüsü bulunamadı.",
    0x8021000C: "Tarayıcı bu ayarı desteklemiyor; kaynak, renk ya da çözünürlüğü değiştirin.",
    0x80210015: "Bağlı tarayıcı bulunamadı.",
    0x80210016: "Tarayıcının kapağı açık.",
    0x80210017: "Tarayıcının lambası kapalı.",
    0x80210064: "Tarama iptal edildi.",
}


class ScanError(Exception):
    """Kullanıcıya olduğu gibi gösterilecek tarama hatası."""


@dataclass
class Page:
    data: bytes  # JPEG ya da PNG
    width: int
    height: int
    dpi: int = 200
    rotation: int = 0  # saat yönünde 0/90/180/270

    def image(self) -> Image.Image:
        img = Image.open(io.BytesIO(self.data))
        img.load()
        return img.rotate(-self.rotation, expand=True) if self.rotation else img

    def thumb(self, side: int = 240) -> Image.Image:
        """Küçük önizleme. JPEG'i küçülterek açtığı için büyük taramalarda da hızlıdır."""
        img = Image.open(io.BytesIO(self.data))
        img.draft("L" if img.mode == "L" else "RGB", (side * 2, side * 2))
        if img.mode == "1":
            img = img.convert("L")
        img.thumbnail((side, side), Image.LANCZOS)
        if self.rotation:
            img = img.rotate(-self.rotation, expand=True)
        return img.convert("RGB")

    def size_mm(self) -> tuple[int, int]:
        w, h = self.width / self.dpi * 25.4, self.height / self.dpi * 25.4
        return (round(h), round(w)) if self.rotation in (90, 270) else (round(w), round(h))


def make_page(img: Image.Image, dpi: int = 0) -> Page:
    """Resmi bellekte az yer tutacak biçimde saklar: siyah-beyaz PNG, ötekiler JPEG."""
    found = img.info.get("dpi")
    if not dpi and found:
        try:
            dpi = int(round(float(found[0])))
        except (TypeError, ValueError, IndexError):
            dpi = 0
    dpi = dpi if 50 <= dpi <= 2400 else 200
    buf = io.BytesIO()
    if img.mode == "1":
        img.save(buf, "PNG", optimize=True)
    else:
        if img.mode not in ("L", "RGB"):
            img = img.convert("RGB")
        img.save(buf, "JPEG", quality=90)
    return Page(buf.getvalue(), img.width, img.height, dpi)


def _code(e: Exception) -> int:
    info = getattr(e, "excepinfo", None)
    for c in ((info[5] if info and len(info) > 5 else None), getattr(e, "hresult", None)):
        if isinstance(c, int) and c != -2147352567:  # DISP_E_EXCEPTION: asıl kod excepinfo içindedir
            return c & 0xFFFFFFFF
    return 0


def describe(e: Exception) -> str:
    code = _code(e)
    if code in ERRORS:
        return ERRORS[code]
    return f"Tarayıcıyla iletişim kurulamadı (kod 0x{code:08X})." if code else f"Tarayıcıyla iletişim kurulamadı: {e}"


def _wia(prog: str):
    try:
        import win32com.client
        return win32com.client.Dispatch(prog)
    except Exception as e:
        raise ScanError("Windows tarama hizmeti (WIA) kullanılamıyor. “Windows Görüntü Alma (WIA)” hizmetinin "
                        "açık olduğundan emin olun.") from e


def _com(fn):
    """COM'u bu iş parçacığında açar, işi yapar; tarayıcı nesneleri bırakıldıktan SONRA kapatır.

    Sıra önemlidir: nesneler COM kapandıktan sonra bırakılırsa Windows hata verir. Bu yüzden hata da
    burada yakalanıp yalın bir ScanError'a çevrilir (asıl hatanın izleme kaydı nesneleri canlı tutmasın).
    """
    import gc

    import pythoncom
    pythoncom.CoInitialize()
    err = None
    try:
        try:
            return fn()
        except ScanError as e:
            err = ScanError(str(e))
        except Exception as e:
            err = ScanError(describe(e))
    finally:
        gc.collect()
        pythoncom.CoUninitialize()
    raise err


def list_scanners() -> list[tuple[str, str]]:
    """Bağlı tarayıcılar: [(aygıt kimliği, ad)]. Hizmet kullanılamıyorsa ScanError verir."""
    def work():
        infos = _wia("WIA.DeviceManager").DeviceInfos
        out = []
        for i in range(1, infos.Count + 1):
            info = infos.Item(i)
            if info.Type == 1:  # tarayıcı
                try:
                    name = str(info.Properties.Item("Name").Value)
                except Exception:
                    name = f"Tarayıcı {i}"
                out.append((str(info.DeviceID), name))
        return out

    return _com(work)


def _set(props, pid: int, value) -> bool:
    try:
        props.Item(str(pid)).Value = value
        return True
    except Exception:
        return False


def _get(props, pid: int):
    try:
        return props.Item(str(pid)).Value
    except Exception:
        return None


def _to_image(image_file) -> Image.Image:
    data = image_file.FileData.BinaryData
    img = Image.open(io.BytesIO(bytes(data)))
    img.load()
    return img


def scan(device_id: str, source: str = "flatbed", mode: str = "color", dpi: int = 200, on_page=None,
         cancelled=lambda: False) -> int:
    """Seçilen tarayıcıdan tarar; her sayfa için on_page(Page) çağırır. Taranan sayfa sayısını döndürür."""
    def work():
        infos = _wia("WIA.DeviceManager").DeviceInfos
        info = None
        for i in range(1, infos.Count + 1):
            if str(infos.Item(i).DeviceID) == device_id:
                info = infos.Item(i)
                break
        if info is None:
            raise ScanError("Seçilen tarayıcı artık bağlı değil. Listeyi yenileyin.")
        dev = info.Connect()
        if source != "flatbed" and not _set(dev.Properties, 3088, _SOURCE_CODE[source]):
            raise ScanError("Bu tarayıcıda belge besleyici yok ya da seçilemiyor; kaynağı “Cam” yapın.")
        if source == "flatbed":
            _set(dev.Properties, 3088, 2)
        pages = 0
        while not cancelled():
            try:
                item = dev.Items.Item(1)
                _set(item.Properties, 6146, _MODE_CODE.get(mode, 1))
                _set(item.Properties, 6147, int(dpi))
                _set(item.Properties, 6148, int(dpi))
                img = _to_image(item.Transfer(FORMAT_BMP))
            except Exception as e:
                if pages and _code(e) == PAPER_EMPTY:  # besleyicideki kâğıt bitti: olağan son
                    break
                raise
            if mode == "bw" and img.mode != "1":
                img = img.convert("L").point(lambda v: 255 if v > 150 else 0).convert("1")
            elif mode == "gray" and img.mode != "L":
                img = img.convert("L")
            pages += 1
            if on_page:
                on_page(make_page(img, int(dpi)))
            if source == "flatbed":
                break
            status = _get(dev.Properties, 3087)  # belge besleyici durumu: 1 = kâğıt hazır
            if isinstance(status, int) and not status & 1:
                break
        return pages

    return _com(work)


def scan_with_dialog() -> Page | None:
    """Windows'un kendi tarama penceresini açar (ayarlar sürücünün penceresinden yapılır). İptalde None döner."""
    dlg = _wia("WIA.CommonDialog")
    try:
        img = dlg.ShowAcquireImage(1, 0, 131072, FORMAT_BMP, False, True, False)
    except Exception as e:
        raise ScanError(describe(e)) from e
    if img is None:
        return None
    return make_page(_to_image(img))


def load_file_pages(path: Path, dpi: int = 200) -> list[Page]:
    """Resim ya da PDF dosyasını tarama sayfası olarak ekler (tarayıcı yokken ya da karışık belgelerde)."""
    from .utils import IMAGE_EXTS, image_frames, open_pdf
    out = []
    if path.suffix.lower() == ".pdf":
        doc = open_pdf(path)
        try:
            for page in doc:
                pix = page.get_pixmap(dpi=dpi, alpha=False)
                out.append(make_page(Image.frombytes("RGB", (pix.width, pix.height), pix.samples), dpi))
        finally:
            doc.close()
    elif path.suffix.lower() in IMAGE_EXTS:
        for img in image_frames(path):
            out.append(make_page(img))
    return out


QUALITY = {"high": (0, 0), "balanced": (75, 200), "small": (55, 150)}  # (JPEG kalitesi, en çok dpi); 0 = dokunma
A4 = (595.28, 841.89)


def pages_to_pdf(pages: list[Page], dst: Path, paper: str = "original", quality: str = "high", title: str = "") -> int:
    """Sayfaları tek PDF yapar. paper: original (tarandığı boyut) | a4 (A4'e sığdır). Sayfa sayısını döndürür."""
    if not pages:
        raise ScanError("Kaydedilecek sayfa yok.")
    q, max_dpi = QUALITY.get(quality, (0, 0))
    doc = fitz.open()
    try:
        for pg in pages:
            data, w, h, dpi = pg.data, pg.width, pg.height, pg.dpi
            if q and not data.startswith(b"\x89PNG"):
                img = Image.open(io.BytesIO(data))
                if max_dpi and dpi > max_dpi:
                    k = max_dpi / dpi
                    img = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
                    w, h, dpi = img.width, img.height, max_dpi
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=q, optimize=True)
                data = buf.getvalue()
            pw, ph = w / dpi * 72, h / dpi * 72
            if pg.rotation in (90, 270):
                pw, ph = ph, pw
            if paper == "a4":
                land = pw > ph
                page_w, page_h = (A4[1], A4[0]) if land else A4
                k = min(page_w / pw, page_h / ph)
                iw, ih = pw * k, ph * k
                rect = fitz.Rect((page_w - iw) / 2, (page_h - ih) / 2, (page_w + iw) / 2, (page_h + ih) / 2)
            else:
                page_w, page_h = pw, ph
                rect = fitz.Rect(0, 0, pw, ph)
            page = doc.new_page(width=page_w, height=page_h)
            page.insert_image(rect, stream=data, rotate=-pg.rotation % 360, keep_proportion=False)
        if title:
            doc.set_metadata({"title": title, "creator": "Dosya Araçları"})
        doc.save(str(dst), garbage=3, deflate=True)
        return doc.page_count
    finally:
        doc.close()
