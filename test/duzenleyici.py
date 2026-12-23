"""PDF Düzenle testleri: pencere açmadan fare/klavye ile öğe ekler, kaydeder, çıkan PDF'i denetler.

Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 duzenleyici.py [ekran_görüntüsü_klasörü]
"""
import sys
from pathlib import Path

from ortak import bitir, fitz, gecici, kontrol, ornek_pdf, pompa, uygulama

app = uygulama()

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox  # noqa: E402

from app.ui import editor, signature  # noqa: E402
from app.ui.editor_items import BoxItem, InkItem, LineItem, MarkupItem  # noqa: E402

klasor = gecici("da_duz_")
ekran = Path(sys.argv[1]) if len(sys.argv) > 1 else None
if ekran:
    ekran.mkdir(parents=True, exist_ok=True)
kaynak = ornek_pdf(klasor / "kaynak.pdf", 3, donuk=True)
kaynak_boyut = kaynak.stat().st_size
resim = klasor / "resim.png"
im = QImage(240, 120, QImage.Format_ARGB32)
im.fill(QColor("#2B7DE9"))
im.save(str(resim))


# ---- kipli pencereler testte beklemesin
class SahteKutu:
    Yes = QMessageBox.Yes
    question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    information = staticmethod(lambda *a, **k: None)
    warning = staticmethod(lambda *a, **k: None)


class SahteDosya:
    ac = str(resim)
    kaydet = ""
    getOpenFileName = staticmethod(lambda *a, **k: (SahteDosya.ac, ""))
    getSaveFileName = staticmethod(lambda *a, **k: (SahteDosya.kaydet, ""))


class SahteGirdi:
    getMultiLineText = staticmethod(lambda *a, **k: ("Deneme notu: şüpheli öğe", True))
    getText = staticmethod(lambda *a, **k: ("ÖZEL DAMGA", True))


class SessizMenu(QMenu):
    def exec(self, *a, **k):
        return None


editor.QMessageBox = SahteKutu
editor.QFileDialog = SahteDosya
editor.QInputDialog = SahteGirdi
editor.QMenu = SessizMenu
editor.reveal = lambda p: None
signature.SignatureDialog.exec = lambda self: 0

ed = editor.EditorPage()
ed.resize(1300, 860)
ed.show()
pompa()
ed.load_files([str(kaynak)])
pompa(30, 0.3)
view = ed.view


def git(sayfa: int, nokta: QPointF) -> QPointF:
    """Sayfa içi noktayı görünür yapar, sahne koordinatını döndürür."""
    sp = ed.pages[sayfa].mapToScene(nokta)
    view.centerOn(sp)
    pompa(5)
    return sp


def fare(tip, sp: QPointF, dugme=Qt.LeftButton, dugmeler=Qt.LeftButton, mod=Qt.NoModifier):
    vp = view.viewport()
    p = QPointF(view.mapFromScene(sp))
    QApplication.sendEvent(vp, QMouseEvent(tip, p, QPointF(vp.mapToGlobal(p.toPoint())), dugme, dugmeler, mod))


def tikla(sayfa: int, x: float, y: float):
    sp = git(sayfa, QPointF(x, y))
    fare(QEvent.MouseButtonPress, sp)
    fare(QEvent.MouseButtonRelease, sp, dugmeler=Qt.NoButton)
    pompa(5)


def surukle(sayfa: int, a: tuple, b: tuple, adim: int = 6, mod=Qt.NoModifier):
    git(sayfa, QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
    pg = ed.pages[sayfa]
    fare(QEvent.MouseButtonPress, pg.mapToScene(QPointF(*a)), mod=mod)
    for i in range(1, adim + 1):
        t = i / adim
        fare(QEvent.MouseMove, pg.mapToScene(QPointF(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)),
             dugme=Qt.NoButton, mod=mod)
    fare(QEvent.MouseButtonRelease, pg.mapToScene(QPointF(*b)), dugmeler=Qt.NoButton, mod=mod)
    pompa(5)


def ogeler(sayfa: int, tur: str | None = None):
    return [i for i in ed.pages[sayfa].edit_items() if tur is None or i.kind == tur]


def yaz(metin: str):
    """Açık yazı kutusuna yazar ve bitirir."""
    kutu = ed.editing_item._inline
    kutu.setPlainText(metin)
    pompa(3)
    kutu.finish()
    pompa(3)


def duz_(s: str) -> str:
    """Bölünmez boşluk ve görünmez tireyi olağan karaktere çevirir (karşılaştırma için)."""
    return s.replace("\u00a0", " ").replace("\u00ad", "-")


def sirali(sayfa: int) -> list[str]:
    """Sayfadaki öğelerin durumu, sıradan bağımsız karşılaştırma için."""
    import json
    return sorted(json.dumps(it.to_dict(), sort_keys=True, ensure_ascii=False) for it in ogeler(sayfa))


def satir(sayfa: int, icerik: str, kacinci: int = 0) -> dict:
    return [ln for ln in ed.page_lines(sayfa) if icerik in ln["text"]][kacinci]


print("1) Açılış")
kontrol(len(ed.pages) == 3 and ed.stack.currentIndex() == 1, "3 sayfa yüklendi")
kontrol(ed.thumbs.count() == 3, "küçük resim listesi 3 sayfa")
pompa(40, 0.3)
kontrol(all(ed.thumbs.item(i).data(Qt.UserRole) for i in range(3)), "küçük resimler çizildi")
kontrol(abs(ed.pages[1].rect().width() - 842) < 1, "döndürülmüş sayfa yatay görünüyor",
        str(ed.pages[1].rect().width()))
kontrol(len(ed.page_lines(0)) == 17, "sayfa satırları okundu (17)", str(len(ed.page_lines(0))))
kontrol(len(ed.page_lines(1)) == 17, "döndürülmüş sayfanın satırları okundu", str(len(ed.page_lines(1))))

print("2) Yazı ekleme (yerinde)")
ed.set_tool("text")
tikla(0, 80, 540)
kontrol(ed.editing_item is not None and ed.editing_item.kind == "text", "tıklayınca yazı kutusu açıldı")
YENI = "Yeni yazı: ğüşıöç ĞÜŞİÖÇ 2027-01"
yaz(YENI)
kontrol(len(ogeler(0, "text")) == 1 and ogeler(0, "text")[0].props["text"] == YENI, "yazı öğesi oluştu")
kontrol(len(ed.undo_stack) == 1, "geri al yığınına 1 kayıt")
yazi = ogeler(0, "text")[0]
tikla(0, 100, 760)
yaz("")
kontrol(len(ogeler(0, "text")) == 1 and len(ed.undo_stack) == 1, "boş bırakılan kutu eklenmedi")
tikla(0, 100, 760)
yaz("Çok satırlı\nikinci satır")
kontrol(len(ogeler(0, "text")) == 2, "çok satırlı yazı eklendi")

print("3) Mevcut yazıyı değiştirme ve silme")
ed.set_tool("textedit")
ln = satir(0, "Toplantı tarihi", 0)
tikla(0, ln["rect"].center().x(), ln["rect"].center().y())
kontrol(ed.editing_item is not None and ed.editing_item.kind == "textedit", "satıra tıklayınca düzenleme açıldı")
duz = ed.editing_item
kontrol(duz.props["family"] == "arial" and abs(duz.props["size"] - 12) < 0.1, "yazı tipi ve boyutu algılandı",
        f"{duz.props['family']} {duz.props['size']}")
kontrol(duz.props["cover"] == "#FFFFFF", "arka plan rengi beyaz algılandı", duz.props["cover"])
DEGISEN = "Toplantı tarihi 20.02.2027 olarak değiştirildi."
yaz(DEGISEN)
kontrol(len(ogeler(0, "textedit")) == 1, "değişiklik öğesi oluştu")
kontrol(abs(duz.pos().y() + 1 + duz.text_layout().first_ascent() - ln["base"][1]) < 0.4,
        "yeni yazı eski satırın taban çizgisinde", f"{duz.pos().y() + 1 + duz.text_layout().first_ascent()} / {ln['base'][1]}")
ln2 = satir(0, "Katılımcı sayısı", 1)
tikla(0, ln2["rect"].center().x(), ln2["rect"].center().y())
yaz("")
sil = [i for i in ogeler(0, "textedit") if i.props.get("deleted")]
kontrol(len(sil) == 1, "boşaltılan satır 'silinecek' olarak işaretlendi")
ln3 = satir(0, "Şube müdürlüğü", 2)
tikla(0, ln3["rect"].center().x(), ln3["rect"].center().y())
ed.editing_item._inline.finish(cancel=True)
pompa(3)
kontrol(len(ogeler(0, "textedit")) == 2, "vazgeçilen düzenleme eklenmedi")
ed.set_tool("textedit")
tikla(0, ln3["rect"].center().x(), ln3["rect"].center().y())
yaz(ln3["text"])
kontrol(len(ogeler(0, "textedit")) == 2, "değiştirilmeyen satır eklenmedi")

print("4) Şekiller")
ed.set_tool("rect")
surukle(0, (80, 580), (200, 640))
ed.set_tool("ellipse")
surukle(0, (220, 640), (300, 690))
ed.set_tool("line")
surukle(0, (320, 650), (420, 690))
ed.set_tool("arrow")
surukle(0, (430, 650), (500, 652), mod=Qt.ShiftModifier)
ed.set_tool("ink")
surukle(0, (90, 720), (240, 745), adim=14)
kontrol(len(ogeler(0, "rect")) == 1 and len(ogeler(0, "ellipse")) == 1, "dikdörtgen ve elips")
kontrol(len(ogeler(0, "line")) == 1 and len(ogeler(0, "arrow")) == 1, "çizgi ve ok")
ok = ogeler(0, "arrow")[0]
kontrol(abs(ok.p1.y() - ok.p2.y()) < 0.01, "Shift ile ok yatay sabitlendi", f"{ok.p1.y()} {ok.p2.y()}")
kontrol(len(ogeler(0, "ink")) == 1 and len(ogeler(0, "ink")[0].points) >= 10, "serbest çizim")
dik = ogeler(0, "rect")[0]
kontrol(abs(dik.rect().width() - 120) < 1.5 and abs(dik.rect().height() - 60) < 1.5, "dikdörtgen boyutu doğru",
        f"{dik.rect().width()}x{dik.rect().height()}")
ed.set_tool("rect")
surukle(0, (300, 300), (301, 301), adim=1)
kontrol(len(ogeler(0, "rect")) == 1, "çok küçük çizim yok sayıldı")

print("5) Yazıyı izleyen işaretler")
h = satir(0, "Sayın ilgili", 0)["rect"]
ed.set_tool("highlight")
surukle(0, (h.left() + 3, h.center().y()), (h.right() - 3, h.center().y()))
u = satir(0, "Şube müdürlüğü", 0)["rect"]
ed.set_tool("underline")
surukle(0, (u.left() + 3, u.center().y()), (u.left() + 120, u.center().y()))
s1 = satir(0, "Sayın ilgili", 1)["rect"]
s2 = satir(0, "Toplantı tarihi", 1)["rect"]
ed.set_tool("strike")
surukle(0, (s1.left() + 60, s1.center().y()), (s2.left() + 90, s2.center().y()))
vur = ogeler(0, "highlight")
kontrol(len(vur) == 1 and isinstance(vur[0], MarkupItem) and len(vur[0].rects) == 1, "vurgu yazıyı izledi")
kontrol(abs(vur[0].rects[0].width() - h.width()) < 8, "vurgu satır genişliğinde",
        f"{vur[0].rects[0].width() if vur else 0} / {h.width()}")
ust = ogeler(0, "strike")
kontrol(len(ust) == 1 and len(ust[0].rects) == 2, "üstü çizili iki satıra yayıldı",
        str(len(ust[0].rects) if ust else 0))
kontrol(len(ogeler(0, "underline")) == 1, "altı çizili")
ed.set_tool("highlight")
surukle(0, (300, 745), (420, 775))
serbest = [i for i in ogeler(0, "highlight") if isinstance(i, BoxItem)]
kontrol(len(serbest) == 1, "yazısız yerde serbest vurgu alanı")

print("6) Damga, resim, imza, not")
ed.choose_stamp("ASLI GİBİDİR", "#1A3A8F")
kontrol(ed.tool == "stamp", "damga aracı seçildi")
tikla(0, 450, 80)
kontrol(len(ogeler(0, "stamp")) == 1 and ed.tool == "select", "damga yerleşti, seçim aracına dönüldü")
ed.stamp_date.setChecked(True)
ed.choose_stamp("ONAYLANDI", "#1E7B34")
tikla(2, 420, 620)
dm = ogeler(2, "stamp")
kontrol(len(dm) == 1 and dm[0].props["sub"], "tarihli damga", str(dm[0].props if dm else ""))
ed.stamp_date.setChecked(False)
ed.set_tool("image")
kontrol(ed.tool == "image", "resim seçildi")
tikla(2, 200, 640)
kontrol(len(ogeler(2, "image")) == 1, "resim yerleşti")
rs = ogeler(2, "image")[0]
kontrol(abs(rs.rect().width() / rs.rect().height() - 2.0) < 0.02, "resmin en-boy oranı korundu")
ed.pending = {"path": str(resim)}
ed.tool = "sign"
ed.place_pending("sign", ed.pages[2], QPointF(430, 720))
kontrol(len(ogeler(2, "sign")) == 1, "imza yerleşti")
ed.set_tool("note")
tikla(2, 540, 100)
kontrol(len(ogeler(2, "note")) == 1 and "şüpheli" in ogeler(2, "note")[0].props["text"], "not eklendi")

print("7) Beyazlatma ve karartma")
k = satir(2, "Katılımcı sayısı", 0)["rect"]
ed.set_tool("redact")
surukle(2, (k.left() - 2, k.top() - 1), (k.right() + 2, k.bottom() + 1))
b = satir(2, "Şube müdürlüğü", 0)["rect"]
ed.set_tool("whiteout")
surukle(2, (b.left() - 2, b.top() - 1), (b.right() + 2, b.bottom() + 1))
kontrol(len(ogeler(2, "redact")) == 1 and len(ogeler(2, "whiteout")) == 1, "karartma ve beyazlatma alanları")

print("8) Döndürülmüş sayfa")
ed.set_tool("text")
tikla(1, 500, 520)
DONUK = "Döndürülmüş sayfaya yazı"
yaz(DONUK)
ed.set_tool("textedit")
dl = satir(1, "Toplantı tarihi", 0)
tikla(1, dl["rect"].center().x(), dl["rect"].center().y())
DONUK2 = "Toplantı ertelendi."
yaz(DONUK2)
ed.choose_stamp("TASLAK", "#D92D20")
tikla(1, 700, 80)
ed.set_tool("rect")
surukle(1, (600, 400), (700, 460))
dh = satir(1, "Sayın ilgili", 0)["rect"]
ed.set_tool("highlight")
surukle(1, (dh.left() + 3, dh.center().y()), (dh.right() - 3, dh.center().y()))
kontrol(len(ogeler(1)) == 5, "döndürülmüş sayfada 5 öğe", str(len(ogeler(1))))

print("9) Seçim, taşıma, boyutlandırma, özellikler")
ed.set_tool("select")
dik = ogeler(0, "rect")[0]
once = dik.pos()
surukle(0, (dik.pos().x() + 60, dik.pos().y() + 0.3), (dik.pos().x() + 90, dik.pos().y() + 20.3))
kontrol(abs(dik.pos().x() - once.x() - 30) < 1.5 and abs(dik.pos().y() - once.y() - 20) < 1.5, "sürükleyince taşındı",
        f"{dik.pos().x() - once.x()}, {dik.pos().y() - once.y()}")
kontrol(dik.isSelected(), "taşınan öğe seçili")
n_geri = len(ed.undo_stack)
w0 = dik.rect().width()
sag_alt = (dik.pos().x() + dik.rect().width(), dik.pos().y() + dik.rect().height())
surukle(0, sag_alt, (sag_alt[0] + 40, sag_alt[1] + 25))
kontrol(abs(dik.rect().width() - w0 - 40) < 2, "köşeden boyutlandı", f"{dik.rect().width()} / {w0}")
kontrol(len(ed.undo_stack) == n_geri + 1, "boyutlandırma geri al yığınında")
ed.fill_btn._pick("#0EA5B7")
ed.color_btn._pick("#1E7B34")
ed.width_spin.setValue(3.0)
ed.opacity_spin.setValue(30)
kontrol(dik.props["fill"] == "#0EA5B7" and dik.props["color"] == "#1E7B34" and dik.props["width"] == 3.0
        and abs(dik.props["opacity"] - 0.7) < 0.001, "renk, dolgu, kalınlık, saydamlık uygulandı", str(dik.props))
ed.scene.clearSelection()
yazi.setSelected(True)
pompa(3)
kontrol(ed.groups["font"].isVisible() and not ed.groups["fill"].isVisible(), "özellik satırı seçime göre değişti")
ed.font_combo.setCurrentIndex(ed.font_combo.findData("times"))
ed.size_spin.setValue(16)
ed.bold_btn.setChecked(True)
ed.under_btn.setChecked(True)
kontrol(yazi.props["family"] == "times" and yazi.props["size"] == 16 and yazi.props["bold"] and yazi.props["underline"],
        "yazı tipi, boyut, kalın, altı çizili uygulandı")
gen = yazi.rect().width()
ed.size_spin.setValue(18)
kontrol(yazi.rect().width() > gen, "boyut büyüyünce kutu genişledi")
ed.nudge(5, -3)
konum = yazi.pos()
ed.undo()
kontrol(abs(yazi.pos().x() - konum.x() + 5) < 0.01, "ok tuşu kaydırması geri alındı")
ed.redo()
kontrol(abs(yazi.pos().x() - konum.x()) < 0.01, "yinelendi")

print("10) Kopyala, yapıştır, çoğalt, tüm sayfalara kopyala, sil")
ed.scene.clearSelection()
dam = ogeler(0, "stamp")[0]
dam.setSelected(True)
ed.copy()
ed.paste()
kontrol(len(ogeler(0, "stamp")) == 2, "kopyala + yapıştır")
ed.duplicate()
kontrol(len(ogeler(0, "stamp")) == 3, "çoğalt")
ed.undo()
ed.undo()
kontrol(len(ogeler(0, "stamp")) == 1, "iki kez geri al")
ed.scene.clearSelection()
dam.setSelected(True)
ed.copy_to_all_pages()
kontrol(len(ogeler(1, "stamp")) == 2 and len(ogeler(2, "stamp")) == 2, "tüm sayfalara kopyalandı")
ed.undo()
kontrol(len(ogeler(1, "stamp")) == 1 and len(ogeler(2, "stamp")) == 1, "tüm sayfalara kopyalama geri alındı")
ed.scene.clearSelection()
el = ogeler(0, "ellipse")[0]
el.setSelected(True)
ed.delete_selected()
kontrol(len(ogeler(0, "ellipse")) == 0, "silindi")
ed.undo()
kontrol(len(ogeler(0, "ellipse")) == 1, "silme geri alındı")
QApplication.clipboard().setText("Panodan gelen yazı")
pompa(3)
ed.paste()
kontrol(any(i.props.get("text") == "Panodan gelen yazı" for i in ogeler(ed._current_page, "text")),
        "sistem panosundan yazı yapıştırıldı")
ed.undo()
ed.scene.clearSelection()
ed.context_menu(ed.pages[0].mapToScene(QPointF(300, 300)), view.mapToGlobal(view.rect().center()))
dam.setSelected(True)
ed.context_menu(dam.sceneBoundingRect().center(), view.mapToGlobal(view.rect().center()))
kontrol(True, "sağ tık menüsü hatasız kuruldu")
ed.reorder(False)
kontrol(dam.zValue() < min(i.zValue() for i in ogeler(0) if i is not dam), "en arkaya gönderildi")
ed.reorder(True)
kontrol(dam.zValue() > max(i.zValue() for i in ogeler(0) if i is not dam), "en öne getirildi")

print("11) Geri al / yinele tutarlılığı")
ed.scene.clearSelection()
sayim = [len(ogeler(i)) for i in range(3)]
durum = [sirali(i) for i in range(3)]
adim = 0
while ed.undo_stack:
    ed.undo()
    adim += 1
kontrol(all(len(ogeler(i)) == 0 for i in range(3)), f"{adim} adım geri alınınca sayfalar boşaldı",
        str([len(ogeler(i)) for i in range(3)]))
while ed.redo_stack:
    ed.redo()
kontrol([len(ogeler(i)) for i in range(3)] == sayim, "hepsi yinelenince aynı sayıda öğe")
simdi = [sirali(i) for i in range(3)]
fark = [(a, b) for x, y in zip(simdi, durum) for a, b in zip(x, y) if a != b]
kontrol(simdi == durum, "öğelerin durumu birebir aynı", str(fark[:1])[:600])

print("12) Belgede bul")
ed.show_find()
ed.find_edit.setText("Toplantı")
ed.find_timer.stop()
ed.run_find()
kontrol(len(ed._hits) == 12, "12 yerde bulundu", str(len(ed._hits)))
ilk = ed._hit_index
ed.find_step(1)
kontrol(ed._hit_index == (ilk + 1) % 12 and "/ 12" in ed.find_count.text(), "sonraki sonuca gidildi",
        ed.find_count.text())
ed.find_edit.setText("zzzyok")
ed.find_timer.stop()
ed.run_find()
kontrol(ed.find_count.text() == "Bulunamadı", "olmayan yazı: bulunamadı")
ed.find_edit.setText("42 kişidir")
ed.find_timer.stop()
ed.run_find()
n_bul = len(ed._hits)
ed.mark_hits()
kontrol(n_bul == 12 and sum(len(ogeler(i, "highlight")) for i in range(3)) >= 5, "bulunanlar vurgulandı", str(n_bul))
ed.undo()
ed.hide_find()
kontrol(not ed.find_bar.isVisible() and not ed._hit_items, "bul çubuğu kapandı")

if ekran:
    ed.goto_page(0)
    ed.set_zoom(1.25)
    view.centerOn(ed.pages[0].mapToScene(QPointF(300, 380)))
    pompa(40, 0.4)
    ed.scene.clearSelection()
    ogeler(0, "rect")[0].setSelected(True)
    pompa(10, 0.1)
    ed.grab().save(str(ekran / "duzenleyici_1.png"))
    ed.goto_page(1)
    ed.fit_page()
    pompa(40, 0.4)
    ed.scene.clearSelection()
    ed.show_find()
    ed.find_edit.setText("belge")
    ed.find_timer.stop()
    ed.run_find()
    pompa(20, 0.2)
    ed.grab().save(str(ekran / "duzenleyici_2_donuk_bul.png"))
    ed.hide_find()
    ed.scene.clearSelection()

print("13) Kaydetme ve çıktının denetimi")
cikti = klasor / "cikti.pdf"
SahteDosya.kaydet = str(cikti)
ed.save()
kontrol(cikti.exists() and not ed.dirty, "kaydedildi")
src = fitz.open(str(kaynak))
out = fitz.open(str(cikti))
kontrol(out.page_count == 3, "sayfa sayısı aynı")
ham0 = out[0].get_text()
t0 = duz_(ham0)
s0 = duz_(src[0].get_text())
kontrol("ğüşıöç ĞÜŞİÖÇ 2027" in t0, "eklenen Türkçe yazı PDF'te")
kontrol(YENI in ham0, "eklenen yazıda boşluk ve tire gerçek karakter (kopyalanır, aranır)", repr(ham0[-80:]))
kontrol("ikinci satır" in t0 and "Çok satırlı" in t0, "çok satırlı yazı PDF'te")
kontrol(DEGISEN in t0, "değiştirilen satır PDF'te")
kontrol(t0.count("15.01.2027") == s0.count("15.01.2027") - 1, "eski satır silindi (yalnızca o satır)",
        f"{t0.count('15.01.2027')} / {s0.count('15.01.2027')}")
kontrol(t0.count("Katılımcı sayısı") == s0.count("Katılımcı sayısı") - 1, "silinen satır PDF'te yok")
kontrol(t0.count("Sayın ilgili") == s0.count("Sayın ilgili") and t0.count("Şube müdürlüğü") == s0.count("Şube müdürlüğü"),
        "komşu satırlar yerinde")
kontrol("ASLI GİBİDİR" in t0, "damga yazısı PDF'te")
# WYSIWYG: yazının PDF'teki yeri ekrandaki yeriyle aynı mı
bul = out[0].search_for("Yeni yazı")
beklenen = yazi.pos()
kontrol(bool(bul) and abs(bul[0].x0 - (beklenen.x() + 2)) < 1.0, "yazının yatay konumu ekrandakiyle aynı",
        f"{bul[0].x0 if bul else None} / {beklenen.x() + 2}")
satirlar = [x for bl in out[0].get_text("dict")["blocks"] if bl["type"] == 0 for x in bl["lines"]]
yeni_satir = [x for x in satirlar if "Yeni yazı" in duz_("".join(s["text"] for s in x["spans"]))]
taban = yazi.pos().y() + 1 + yazi.text_layout().first_ascent()
kontrol(bool(yeni_satir) and abs(yeni_satir[0]["spans"][0]["origin"][1] - taban) < 0.6,
        "yazının taban çizgisi ekrandakiyle aynı",
        f"{yeni_satir[0]['spans'][0]['origin'][1] if yeni_satir else None} / {taban}")
sp = yeni_satir[0]["spans"][0] if yeni_satir else {}
kontrol("Times" in sp.get("font", "") and abs(sp.get("size", 0) - 18) < 0.1 and bool(sp.get("flags", 0) & 16),
        "yazı tipi Times, kalın, 18 pt", f"{sp.get('font')} {sp.get('size')} {sp.get('flags')}")
gen_pdf = yeni_satir[0]["bbox"][2] - yeni_satir[0]["bbox"][0] if yeni_satir else 0
kontrol(abs(gen_pdf - (yazi.rect().width() - 4)) < 2.5, "yazının genişliği ekrandakiyle aynı",
        f"{gen_pdf} / {yazi.rect().width() - 4}")
deg = [x for x in satirlar if "20.02.2027" in "".join(s["text"] for s in x["spans"])]
kontrol(bool(deg) and abs(deg[0]["spans"][0]["origin"][1] - ln["base"][1]) < 0.6
        and abs(deg[0]["spans"][0]["origin"][0] - ln["base"][0]) < 0.6, "değiştirilen satır eski yerinde",
        f"{deg[0]['spans'][0]['origin'] if deg else None} / {ln['base']}")
beyaz = [d for d in out[0].get_drawings() if d.get("fill") == (1.0, 1.0, 1.0)]
kontrol(len(beyaz) == 0, "yazı değiştirirken beyaz kutu çizilmedi", str(len(beyaz)))
turler = sorted(a.type[1] for a in out[0].annots())
kontrol(turler.count("Highlight") == 1 and "Underline" in turler and "StrikeOut" in turler, "vurgu/altı/üstü çizili açıklamaları",
        str(turler))
kontrol("Square" in turler, "serbest vurgu alanı", str(turler))
ciz0, ciz1 = len(src[0].get_drawings()), len(out[0].get_drawings())
kontrol(ciz1 >= ciz0 + 5, "şekiller çizildi", f"{ciz0} → {ciz1}")
sari = [d for d in out[0].get_drawings() if d.get("fill") and abs(d["fill"][0] - 0.055) < 0.01
        and abs(d["fill"][2] - 0.718) < 0.01]
kontrol(len(sari) == 1 and abs((sari[0].get("fill_opacity") or 1) - 0.7) < 0.02, "dolgu rengi ve saydamlık PDF'te",
        str([(d.get("fill"), d.get("fill_opacity")) for d in sari]))
# sayfa 3
t2 = duz_(out[2].get_text())
s2t = duz_(src[2].get_text())
kontrol(t2.count("Katılımcı sayısı") == s2t.count("Katılımcı sayısı") - 1, "karartılan yazı PDF'ten kalıcı silindi")
kontrol(t2.count("Şube müdürlüğü") == s2t.count("Şube müdürlüğü"), "beyazlatılan yazı metin olarak duruyor (beklenen)")
kontrol(len(out[2].get_images()) == 2, "resim ve imza PDF'te", str(len(out[2].get_images())))
kontrol("ONAYLANDI" in t2 and any(c.isdigit() for c in t2.split("ONAYLANDI")[1][:14]), "tarihli damga PDF'te")
kontrol(any(a.type[1] == "Text" and "şüpheli" in a.info.get("content", "") for a in out[2].annots()), "not PDF'te")
pix = out[2].get_pixmap()
orta = pix.pixel(int(k.center().x()), int(k.center().y()))
kontrol(orta[:3] == (0, 0, 0), "karartılan alan siyah", str(orta))
borta = pix.pixel(int(b.center().x()), int(b.center().y()))
kontrol(borta[:3] == (255, 255, 255), "beyazlatılan alan beyaz", str(borta))
# döndürülmüş sayfa
p1 = out[1]
kontrol(p1.rotation == 90, "sayfanın döndürmesi korundu")
t1 = duz_(p1.get_text())
kontrol(DONUK in t1 and DONUK2 in t1 and "TASLAK" in t1, "döndürülmüş sayfaya yazılanlar PDF'te")
kontrol(t1.count("15.01.2027") == src[1].get_text().count("15.01.2027") - 1, "döndürülmüş sayfada eski satır silindi")
m = p1.rotation_matrix
dsat = [(lnx, fitz.Point(lnx["spans"][0]["origin"]) * m, fitz.Point(lnx["dir"]))
        for bl in p1.get_text("dict")["blocks"] if bl["type"] == 0 for lnx in bl["lines"]]
yeni = [x for x in dsat if DONUK in duz_("".join(s["text"] for s in x[0]["spans"]))]
dy = ogeler(1, "text")[0]
kontrol(bool(yeni) and abs(yeni[0][1].x - (dy.pos().x() + 2)) < 1.0
        and abs(yeni[0][1].y - (dy.pos().y() + 1 + dy.text_layout().first_ascent())) < 0.8,
        "döndürülmüş sayfada yazı doğru yerde", f"{yeni[0][1] if yeni else None} / {dy.pos()}")
orn = [x for x in dsat if "Sayın ilgili" in duz_("".join(s["text"] for s in x[0]["spans"]))]
kontrol(bool(yeni) and bool(orn) and abs(yeni[0][2].x - orn[0][2].x) < 0.01 and abs(yeni[0][2].y - orn[0][2].y) < 0.01,
        "döndürülmüş sayfada yazı öbür satırlarla aynı yönde")
deg1 = [x for x in dsat if DONUK2 in duz_("".join(s["text"] for s in x[0]["spans"]))]
kontrol(bool(deg1) and abs(deg1[0][1].x - dl["base"][0]) < 0.8 and abs(deg1[0][1].y - dl["base"][1]) < 0.8,
        "döndürülmüş sayfada değiştirilen satır eski yerinde", f"{deg1[0][1] if deg1 else None} / {dl['base']}")
vr = [a for a in p1.annots() if a.type[1] == "Highlight"]
kontrol(len(vr) == 1 and abs((vr[0].rect * m).width - dh.width()) < 8, "döndürülmüş sayfada vurgu yerinde",
        f"{(vr[0].rect * m) if vr else None} / {dh}")
src.close()
out.close()
# kaynak değişmedi
kontrol(fitz.open(str(kaynak))[0].get_text().count("15.01.2027") == 4 and kaynak.stat().st_size == kaynak_boyut,
        "kaynak dosya değişmedi")

if ekran:
    d = fitz.open(str(cikti))
    for i in range(3):
        d[i].get_pixmap(dpi=110).save(str(ekran / f"cikti_sayfa{i + 1}.png"))
    d.close()

print("14) İmzalama kipi")
im_ed = editor.EditorPage(sign_mode=True)
im_ed.resize(1100, 760)
im_ed.show()
im_ed.load_files([str(kaynak)])
pompa(30, 0.3)
kontrol(set(im_ed.tool_buttons) == {"select", "sign", "text", "stamp", "ink"}, "imzalama kipinde sade araç çubuğu",
        str(sorted(im_ed.tool_buttons)))
kontrol(im_ed.tool == "select", "imza penceresi iptal edilince seçim aracında kaldı")
im_ed.pending = {"path": str(resim)}
im_ed.tool = "sign"
im_ed.place_pending("sign", im_ed.pages[0], QPointF(420, 730))
SahteDosya.kaydet = str(klasor / "imzali.pdf")
im_ed.save()
kontrol((klasor / "imzali.pdf").exists() and len(fitz.open(str(klasor / "imzali.pdf"))[0].get_images()) == 1,
        "imzalı PDF kaydedildi")
if ekran:
    im_ed.grab().save(str(ekran / "duzenleyici_3_imza.png"))

sys.exit(bitir("PDF Düzenle"))
