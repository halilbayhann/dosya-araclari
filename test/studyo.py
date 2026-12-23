"""PDF Sayfa Düzenleyici (ayrı program) testi: pencere, düğmeler, menüler, kaydetme.

Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 studyo.py [çıktı_klasörü]
"""
import sys
import time
from pathlib import Path

from ortak import bitir, fitz, gecici, kontrol, ornek_pdf, pompa, uygulama

app = uygulama()

from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtWidgets import QMenu, QMessageBox, QPushButton, QToolButton  # noqa: E402

from app.studio import window  # noqa: E402
from app.ui import theme  # noqa: E402

klasor = Path(sys.argv[1]) if len(sys.argv) > 1 else gecici("da_studyo_")
klasor = klasor / time.strftime("calisma_%H%M%S")
klasor.mkdir(parents=True, exist_ok=True)

menuler = []


class SessizMenu(QMenu):
    """Menü açılıp beklemez; içindeki satırlar denetlenmek üzere kaydedilir."""

    def exec(self, *a, **k):
        menuler.append([(x.text(), not x.icon().isNull()) for x in self.actions() if not x.isSeparator()])
        return None


class Dosya:
    dizin = ""

    @classmethod
    def getExistingDirectory(cls, *a, **k):
        return cls.dizin

    @classmethod
    def getOpenFileNames(cls, *a, **k):
        return [], ""

    @classmethod
    def getSaveFileName(cls, *a, **k):
        return "", ""


class Kutu:
    Yes, No, Ok = QMessageBox.Yes, QMessageBox.No, QMessageBox.Ok
    cagri: list = []

    @classmethod
    def warning(cls, _p, title, text="", *a, **k):
        cls.cagri.append((title, text))
        return QMessageBox.Ok

    information = critical = warning

    @classmethod
    def question(cls, *a, **k):
        return QMessageBox.Yes


window.QMenu = SessizMenu
window.QFileDialog = Dosya
window.QMessageBox = Kutu
gosterilen = []
window.reveal = lambda p: gosterilen.append(str(p))

a = ornek_pdf(klasor / "birinci.pdf", 5)
b = ornek_pdf(klasor / "ikinci.pdf", 3)

print("1) Pencere ve düğmeler")
win = window.StudioWindow()
win.resize(1320, 820)
win.show()
pompa(20, 0.1)
EMOJI = "📂🕘⧓⇄↶↷🖨⚙💾☑◀▶↺↻⧉▭✂⇲🗑❓📁📄📑👁📋"
dugmeler = win.findChildren(QPushButton) + win.findChildren(QToolButton)
kontrol(not [d.text() for d in dugmeler if any(ch in d.text() for ch in EMOJI)], "düğmelerde emoji kalmadı",
        str([d.text() for d in dugmeler if any(ch in d.text() for ch in EMOJI)]))
ikonlu = [d for d in win.findChildren(QPushButton) if not d.icon().isNull()]
kontrol(len(ikonlu) >= 22, f"araç çubuğu düğmeleri çizgi ikonlu ({len(ikonlu)} düğme)")
kontrol(not win.undo_btn.isEnabled() and not win.redo_btn.isEnabled() and win.undo_btn.text() == "", "geri al / yinele başlangıçta kapalı")
win.grab().save(str(klasor / "studyo_bos.png"))

win.add_files([str(a), str(b)])
pompa(60, 0.8)
kontrol(len(win.ws.rows) == 2 and win.ws.total_pages() == 8, "2 dosya → 2 belge satırı, 8 sayfa")
satir = win.rows[win.ws.rows[0].uid]
kontrol(len([x for x in satir.findChildren(QPushButton) if not x.icon().isNull()]) >= 2, "satır başlığındaki Böl / Kaydet düğmeleri ikonlu")

print("2) Sayfa işlemleri (araç çubuğu düğmeleriyle)")


def dugme(ipucu: str) -> QPushButton:
    for d in win.findChildren(QPushButton):
        if d.toolTip().startswith(ipucu):
            return d
    raise AssertionError(ipucu)


r0 = win.ws.rows[0]
ilk, ikinci = r0.pages[0].uid, r0.pages[1].uid
win.refresh(select=[ikinci])
pompa()
kontrol(win.selected_uids() == [ikinci], "sayfa seçildi")
dugme("Seçili sayfayı bir sıra öne al").click()
kontrol(win.ws.rows[0].pages[0].uid == ikinci, "Öne al: 2. sayfa başa geçti")
dugme("Seçili sayfayı bir sıra arkaya al").click()
kontrol(win.ws.rows[0].pages[1].uid == ikinci, "Arkaya al: eski yerine döndü")
dugme("Seçili sayfaları sağa döndür").click()
kontrol(win.ws.rows[0].pages[1].rot % 360 == 90, "Sağa döndür", str(win.ws.rows[0].pages[1].rot))
dugme("Seçili sayfaları sola döndür").click()
kontrol(win.ws.rows[0].pages[1].rot % 360 == 0, "Sola döndür")
dugme("Seçili sayfaların kopyasını").click()
kontrol(len(win.ws.rows[0].pages) == 6, "Çoğalt: 6 sayfa")
dugme("Seçili sayfanın arkasına boş sayfa").click()
kontrol(len(win.ws.rows[0].pages) == 7, "Boş sayfa eklendi")
kontrol(win.undo_btn.isEnabled(), "geri al açıldı")
win.undo_btn.click()
win.undo_btn.click()
kontrol(len(win.ws.rows[0].pages) == 5 and win.redo_btn.isEnabled(), "iki kez geri al: 5 sayfa, yinele açık")
win.redo_btn.click()
kontrol(len(win.ws.rows[0].pages) == 6, "yinele: 6 sayfa")
win.refresh(select=[win.ws.rows[0].pages[2].uid])
dugme("Seçili sayfaları sil").click()
kontrol(len(win.ws.rows[0].pages) == 5, "Sil: 5 sayfa")
win.refresh(select=[win.ws.rows[0].pages[3].uid])
dugme("Seçili sayfadan itibaren belgeyi ikiye böl").click()
kontrol(len(win.ws.rows) == 3 and len(win.ws.rows[0].pages) == 3, "Buradan böl: 3 belge", str([len(r.pages) for r in win.ws.rows]))
dugme("Tüm belgeleri sırasıyla tek belgede birleştir").click()
pompa()
kontrol(len([r for r in win.ws.rows if r.pages]) == 1 and win.ws.total_pages() == 8, "Birleştir: tek belge, 8 sayfa",
        str([len(r.pages) for r in win.ws.rows]))

print("3) Menüler")
menuler.clear()
uid = win.ws.rows[0].uid
win.row_menu(uid, None)
kontrol(len(menuler) == 1 and len(menuler[0]) >= 11 and all(i for _t, i in menuler[0]), "belge menüsü: bütün satırlar ikonlu",
        str(menuler[-1:]))
kontrol(not any(ch in t for t, _i in menuler[0] for ch in EMOJI), "belge menüsünde emoji yok")
win.refresh(select=[win.ws.rows[0].pages[0].uid])
win.page_menu(QPoint(0, 0), uid, 0)
kontrol(len(menuler) == 2 and len(menuler[1]) >= 14 and all(i for t, i in menuler[1]), "sayfa menüsü: bütün satırlar ikonlu",
        str([t for t, i in menuler[-1] if not i]))
win.refresh(select=[])
win.page_menu(QPoint(0, 0), uid, 0)
kontrol(len(menuler) == 3 and len(menuler[2]) == 2, "boş alana sağ tık menüsü (2 satır)", str(menuler[-1]))
win.select_btn.menu().aboutToShow.emit()
kontrol(len(win.select_btn.menu().actions()) >= 8, "Seç menüsü doldu")

print("4) Kaydetme")
cikti = klasor / "kayit"
cikti.mkdir()
Dosya.dizin = str(cikti)
dugme("Her belgeyi ayrı PDF olarak").click()
pompa()
pdfler = sorted(cikti.glob("*.pdf"))
kontrol(len(pdfler) == 1, "Tümünü kaydet: 1 PDF", str(pdfler))
if pdfler:
    d = fitz.open(str(pdfler[0]))
    kontrol(d.page_count == 8, "kaydedilen PDF 8 sayfa", str(d.page_count))
    d.close()
kontrol(not win.show_btn.isHidden() and "kaydedildi" in win.status.text().lower() or bool(win.last_saved), "kayıt bildirildi")
win.grab().save(str(klasor / "studyo.png"))
theme.apply(app, "dark")
pompa(20, 0.2)
win.grab().save(str(klasor / "studyo_koyu.png"))
theme.apply(app, "light")

print("5) Yardım, önizleme ve bölme pencereleri")
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QTextBrowser  # noqa: E402

from app.studio.views import HelpDialog, PreviewDialog, SplitDialog  # noqa: E402

yardim = HelpDialog(win)
tb = yardim.findChild(QTextBrowser)
kontrol(tb is not None and "Öne al" in tb.toPlainText() and not any(ch in tb.toPlainText() for ch in EMOJI),
        "yardım metni düğme adlarıyla uyumlu (emoji yok)")
yardim.deleteLater()


def bos_resim(k, w, h):
    img = QImage(max(1, w), max(1, h), QImage.Format_RGB32)
    img.fill(0xFFFFFFFF)
    return img


donme = []
oniz = PreviewDialog(win, "Önizleme", 3, bos_resim, lambda k: f"Sayfa {k + 1}", 0, rotate=lambda k, d: donme.append(d))
oniz.show()
pompa(10)
kontrol(not oniz.prev_btn.isEnabled() and oniz.next_btn.isEnabled() and not oniz.next_btn.icon().isNull()
        and oniz.next_btn.text().strip() == "Sonraki", "önizleme: Önceki / Sonraki düğmeleri ikonlu")
oniz.next_btn.click()
kontrol(oniz.i == 1 and oniz.prev_btn.isEnabled(), "Sonraki → 2. sayfa")
oniz.grab().save(str(klasor / "studyo_onizleme.png"))
oniz.close()
bol = SplitDialog(win, "belge", 8, [])
bol.show()
pompa(10)
kontrol(bol.save_btn.objectName() == "Primary" and not bol.save_btn.icon().isNull(), "bölme penceresi: Böl ve kaydet düğmesi")
bol.grab().save(str(klasor / "studyo_bol.png"))
bol.close()
win.close()
print(f"\nÇıktılar: {klasor}")
sys.exit(bitir("Sayfa Düzenleyici"))
