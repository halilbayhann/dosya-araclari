"""Üç özel ekranın testleri: Toplu Yeniden Adlandır, Yer İmi Düzenle, Tarayıcıdan PDF'e.

Gerçek tarayıcı gerekmez: tarama adımı sahte bir tarayıcıyla denenir; gerçek aygıt listesi yalnızca okunur.
Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 sayfalar.py [çıktı_klasörü]
"""
import sys
import time
from pathlib import Path

from ortak import bitir, fitz, gecici, kontrol, ornek_pdf, pompa, uygulama

app = uygulama()

from PIL import Image, ImageDraw  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from app import renamer, scanner  # noqa: E402
from app.ui import bookmark_page, rename_page, scan_page  # noqa: E402

klasor = Path(sys.argv[1]) if len(sys.argv) > 1 else gecici("da_sayfalar_")
klasor = klasor / time.strftime("calisma_%H%M%S")
klasor.mkdir(parents=True, exist_ok=True)


class Kutu:
    """QMessageBox yerine: pencere açmaz, sorulanı kaydeder, ayarlanan cevabı verir."""
    Yes, No, Ok = QMessageBox.Yes, QMessageBox.No, QMessageBox.Ok
    cevap = QMessageBox.Yes
    cagri: list = []

    @classmethod
    def question(cls, _parent, title, text="", *a, **k):
        cls.cagri.append(("soru", title, text))
        return cls.cevap

    @classmethod
    def warning(cls, _parent, title, text="", *a, **k):
        cls.cagri.append(("uyarı", title, text))
        return QMessageBox.Ok

    information = critical = warning


class Dosya:
    """QFileDialog yerine."""
    kaydet = ""
    ac: list = []
    dizin = ""

    @classmethod
    def getSaveFileName(cls, *a, **k):
        return cls.kaydet, ""

    @classmethod
    def getOpenFileNames(cls, *a, **k):
        return list(cls.ac), ""

    @classmethod
    def getOpenFileName(cls, *a, **k):
        return (cls.ac[0] if cls.ac else ""), ""

    @classmethod
    def getExistingDirectory(cls, *a, **k):
        return cls.dizin


acilan = []
for modul in (rename_page, bookmark_page, scan_page):
    modul.QMessageBox = Kutu
    modul.QFileDialog = Dosya
    modul.reveal = lambda p, _m=modul.__name__: acilan.append(("göster", str(p)))
scan_page.open_path = lambda p: acilan.append(("aç", str(p)))


def bekle(kosul, sure: float = 20.0) -> bool:
    son = time.time() + sure
    while time.time() < son:
        app.processEvents()
        if kosul():
            return True
        time.sleep(0.02)
    return False


def goruntu(w, ad: str):
    w.resize(1180, 760)
    w.show()
    pompa(30, 0.1)
    w.grab().save(str(klasor / ad))


def sutun(tablo, c: int) -> list[str]:
    return [tablo.item(r, c).text() for r in range(tablo.rowCount())]


# ====================================================================== 1) Toplu Yeniden Adlandır
print("1) Toplu Yeniden Adlandır ekranı")
d1 = klasor / "adlandir"
d1.mkdir()
for ad in ("rapor 10.pdf", "rapor 2.pdf", "rapor 1.pdf", "Çizelge.xlsx", "notlar.TXT"):
    (d1 / ad).write_bytes(b"x")
sp = rename_page.RenamePage()
kontrol(not sp.apply_btn.isEnabled() and sp.table.rowCount() == 0, "boşken işlem düğmesi kapalı")
sp.load_files([str(d1)])
kontrol(sp.table.rowCount() == 5, "klasörden 5 dosya eklendi", str(sp.table.rowCount()))
kontrol(not sp.apply_btn.isEnabled() and "değişmiyor" in sp.summary.text(), "kural yokken ad değişmiyor, düğme kapalı",
        sp.summary.text())
sp.load_files([str(d1 / "rapor 1.pdf"), str(d1)])
kontrol(sp.table.rowCount() == 5, "aynı dosya ikinci kez eklenmiyor")

sp.sort.setCurrentIndex(sp.sort.findData("name"))
sp.pattern.setText("Belge {n}")
kontrol(bekle(lambda: sp.table.item(0, 1).text().startswith("Belge")), "kural yazınca önizleme kendiliğinden yenilendi")
kontrol(sutun(sp.table, 0) == ["Çizelge.xlsx", "notlar.TXT", "rapor 1.pdf", "rapor 2.pdf", "rapor 10.pdf"],
        "ada göre sıralama doğal (1-2-10) ve Türkçe", str(sutun(sp.table, 0)))
kontrol(sutun(sp.table, 1) == ["Belge 001.xlsx", "Belge 002.TXT", "Belge 003.pdf", "Belge 004.pdf", "Belge 005.pdf"],
        "numaralı yeni adlar", str(sutun(sp.table, 1)))
kontrol(sp.apply_btn.isEnabled() and "5 dosyanın adı değişecek" in sp.summary.text(), "özet ve düğme açık", sp.summary.text())
sp.lower_ext.setChecked(True)
sp.refresh()
kontrol(sp.table.item(1, 1).text() == "Belge 002.txt", "uzantı küçük harfe çevrildi")
sp.lower_ext.setChecked(False)

sp.pattern.setText("Aynı")
sp.refresh()
kontrol(not sp.apply_btn.isEnabled() and "sorun" in sp.summary.text(), "çakışan adlarda işlem engellendi", sp.summary.text())
kontrol(sum("aynı ad" in t.lower() or "çakış" in t.lower() for t in sutun(sp.table, 2)) >= 3, "çakışan satırlar işaretli",
        str(sutun(sp.table, 2)))
goruntu(sp, "adlandir_cakisma.png")

sp.pattern.setText("{ad}")
sp.find.setText("rapor")
sp.replace.setText("Tutanak")
sp.refresh()
kontrol(sp.summary.text().startswith("3 dosyanın adı değişecek, 2 dosya aynı"), "bul-değiştir: 3 değişiyor, 2 aynı", sp.summary.text())
goruntu(sp, "adlandir.png")
sp.apply()
kontrol(sorted(p.name for p in d1.iterdir()) == sorted(["Tutanak 1.pdf", "Tutanak 2.pdf", "Tutanak 10.pdf", "Çizelge.xlsx",
                                                        "notlar.TXT"]), "dosyalar diskte yeniden adlandırıldı",
        str(sorted(p.name for p in d1.iterdir())))
kontrol("3 dosya yeniden adlandırıldı" in sp.summary.text() and sp.undo_btn.isEnabled(), "sonuç bildirildi, geri al açık",
        sp.summary.text())
kontrol(sp.table.rowCount() == 5 and "Tutanak 1.pdf" in sutun(sp.table, 0) and sp.pattern.text() == "{ad}"
        and not sp.find.text(), "liste yeni adlarla güncellendi, kurallar sıfırlandı")
sp.undo()
kontrol(sorted(p.name for p in d1.iterdir()) == sorted(["rapor 1.pdf", "rapor 2.pdf", "rapor 10.pdf", "Çizelge.xlsx",
                                                        "notlar.TXT"]), "geri al: eski adlar geri geldi")
kontrol("Geri alındı: 3 dosya" in sp.summary.text() and not sp.undo_btn.isEnabled(), "geri alma bildirildi, düğme kapandı",
        sp.summary.text())

d2 = klasor / "cok"
d2.mkdir()
for i in range(30):
    (d2 / f"f{i:02d}.txt").write_bytes(b"x")
sp.clear()
kontrol(sp.table.rowCount() == 0, "liste temizlendi")
Dosya.dizin = str(d2)
sp.add_folder()
sp.pattern.setText("D {n}")
sp.refresh()
Kutu.cagri.clear()
Kutu.cevap = QMessageBox.No
sp.apply()
kontrol(len(Kutu.cagri) == 1 and (d2 / "f00.txt").exists(), "25+ dosyada onay soruluyor; Hayır denince dokunulmuyor")
Kutu.cevap = QMessageBox.Yes
sp.apply()
kontrol((d2 / "D 001.txt").exists() and (d2 / "D 030.txt").exists() and not (d2 / "f00.txt").exists(),
        "Evet denince 30 dosya adlandırıldı")
sp._reveal()
kontrol(acilan and acilan[-1][0] == "göster", "klasörde göster çağrısı")
sp.undo()
kontrol((d2 / "f00.txt").exists() and (d2 / "f29.txt").exists(), "30 dosya geri alındı")
when, pairs = renamer.load_log()
kontrol(not pairs, "geri alma kaydı temizlendi")
sp.close()

# ====================================================================== 2) Yer İmi Düzenle
print("2) Yer İmi Düzenle ekranı")
pdf = ornek_pdf(klasor / "belge.pdf", sayfa=4)
bp = bookmark_page.BookmarkPage()
kontrol(not bp.save_btn.isEnabled() and not bp.buttons[0].isEnabled(), "PDF açılmadan düğmeler kapalı")
bp.load_files([str(klasor / "yok.txt")])
kontrol(bp.doc is None, "PDF olmayan dosya yok sayıldı")
bozuk = klasor / "bozuk.pdf"
bozuk.write_bytes(b"bu bir pdf degil")
Kutu.cagri.clear()
bp.load_files([str(bozuk)])
kontrol(bp.doc is None and Kutu.cagri and Kutu.cagri[-1][0] == "uyarı", "bozuk PDF'te anlaşılır uyarı")
bp.load_files([str(pdf)])
goruntu(bp, "yerimi_acilis.png")
kontrol(bp.doc is not None and bp.count() == 3 and bp.tree.topLevelItemCount() == 2, "3 yer imi okundu (2 ana + 1 alt)",
        f"{bp.count()} / {bp.tree.topLevelItemCount()}")
kontrol(bp.tree.topLevelItem(1).childCount() == 1 and bp.tree.topLevelItem(1).child(0).text(0) == "Alt başlık",
        "alt başlık girintili")
kontrol(not bp.dirty and "belge.pdf" in bp.title.text() and "*" not in bp.title.text(), "açılışta değişiklik yok")
kontrol(bp.count_lbl.text() == "3 yer imi" and bp.page_total.text() == "/ 4", "sayaçlar", bp.count_lbl.text())

bp.tree.setCurrentItem(bp.tree.topLevelItem(1))
pompa()
kontrol(bp.page_spin.value() == 2 and not bp.preview.pixmap().isNull(), "yer imine tıklayınca sayfası gösterildi")
bp.show_page(4)
bp.add_item()
pompa()
yeni = bp.tree.currentItem()
kontrol(bp.count() == 4 and yeni.text(1) == "4" and yeni.parent() is None and bp.tree.indexOfTopLevelItem(yeni) == 2,
        "yeni yer imi görünen sayfaya, seçilinin altına eklendi", f"{yeni.text(0)} {yeni.text(1)}")
kontrol(bp.dirty and bp.title.text().endswith("*"), "değişiklik işareti (*)")
bp.tree.setFocus()
yeni.setText(0, "Sonuç ve Öneriler")
yeni.setText(1, "99")
kontrol(yeni.text(1) == "4", "sayfa numarası belge sınırına çekildi", yeni.text(1))
yeni.setText(1, "abc")
kontrol(yeni.text(1).isdigit(), "geçersiz sayfa numarası düzeltildi", yeni.text(1))
yeni.setText(1, "4")
yeni.setText(0, "   ")
kontrol(yeni.text(0) == "(adsız)", "boş başlık adsız yapıldı")
yeni.setText(0, "Sonuç ve Öneriler")

bp.shift_level(1)
kontrol(yeni.parent() is bp.tree.topLevelItem(1) and bp.tree.topLevelItem(1).childCount() == 2, "alt başlık yapıldı")
bp.move(-1)
kontrol(yeni.parent().indexOfChild(yeni) == 0, "yukarı taşındı")
bp.move(-1)
kontrol(yeni.parent().indexOfChild(yeni) == 0, "en üstteyken yukarı taşıma etkisiz")
bp.move(1)
kontrol(yeni.parent().indexOfChild(yeni) == 1, "aşağı taşındı")
bp.shift_level(-1)
kontrol(yeni.parent() is None and bp.tree.indexOfTopLevelItem(yeni) == 2, "üst düzeye çıkarıldı")
bp.tree.setCurrentItem(bp.tree.topLevelItem(0))
bp.shift_level(1)
kontrol(bp.tree.topLevelItem(0).text(0) == "Giriş" and "İlk sıradaki" in bp.status.text(), "ilk öğe alt başlık yapılamıyor")
bp.show_page(3)
bp.assign_page()
kontrol(bp.tree.topLevelItem(0).text(1) == "3", "seçili yer imi görünen sayfaya bağlandı")
bp.tree.topLevelItem(0).setText(1, "1")

Kutu.cagri.clear()
Kutu.cevap = QMessageBox.No
bp.tree.setCurrentItem(bp.tree.topLevelItem(1))
bp.delete_item()
kontrol(bp.count() == 4 and len(Kutu.cagri) == 1, "alt başlıklı öğe silinirken soruluyor; Hayır → silinmedi")
bp.tree.setCurrentItem(bp.tree.topLevelItem(1).child(0))
bp.delete_item()
kontrol(bp.count() == 3 and len(Kutu.cagri) == 1, "tek öğe sormadan silindi")
goruntu(bp, "yerimi.png")

cikti = klasor / "belge_yerimli.pdf"
Dosya.kaydet = str(pdf)
Kutu.cagri.clear()
bp.save()
kontrol(Kutu.cagri and "Farklı" in Kutu.cagri[-1][1] and bp.dirty, "kaynağın üzerine yazma engellendi")
Dosya.kaydet = str(cikti)
onceki = pdf.read_bytes()
bp.save()
kontrol(cikti.exists() and not bp.dirty and "*" not in bp.title.text(), "kaydedildi, değişiklik işareti kalktı")
kontrol(pdf.read_bytes() == onceki, "kaynak dosya değişmedi")
if cikti.exists():
    d = fitz.open(str(cikti))
    toc = d.get_toc()
    kontrol([t[:3] for t in toc] == [[1, "Giriş", 1], [1, "Bölüm 2", 2], [1, "Sonuç ve Öneriler", 4]],
            "kaydedilen PDF'in yer imleri doğru", str(toc))
    kontrol(d.page_count == 4, "sayfa sayısı aynı")
    d.close()

Kutu.cevap = QMessageBox.Yes
Kutu.cagri.clear()
bp.auto_detect()
kontrol(bp.count() == 4 and [i["title"] for i in bp.items()][0].startswith("Örnek Belge"),
        "başlıkları otomatik bul: 4 sayfa başlığı", str([i["title"] for i in bp.items()]))
kontrol(any(c[0] == "soru" for c in Kutu.cagri), "mevcut yer imleri değişmeden önce soruldu")
bp.clear_all()
kontrol(bp.count() == 0 and bp.dirty, "tümünü sil")
Kutu.cevap = QMessageBox.No
bp.load_files([str(cikti)])
kontrol(bp.path == pdf, "kaydedilmemiş değişiklik varken başka dosya açma: Hayır → açılmadı")
Kutu.cevap = QMessageBox.Yes
bp.load_files([str(cikti)])
kontrol(bp.path == cikti and bp.count() == 3 and not bp.dirty, "Evet → yeni dosya açıldı")
bp.doc.close()
bp.close()

# ====================================================================== 3) Tarayıcıdan PDF'e
print("3) Tarayıcıdan PDF'e ekranı")


def sahte_sayfa(yazi: str, renk=(255, 255, 255), boyut=(1654, 2339), mod="RGB") -> Image.Image:
    img = Image.new("RGB", boyut, renk)
    c = ImageDraw.Draw(img)
    c.rectangle([100, 100, boyut[0] - 100, 400], outline=(0, 0, 0), width=8)
    c.text((160, 200), yazi, fill=(0, 0, 0))
    c.rectangle([100, 600, 500, 800], fill=(200, 30, 30))
    return img.convert(mod) if mod != "RGB" else img


# -- çekirdek
pg = scanner.make_page(sahte_sayfa("A"), 200)
kontrol(pg.data[:2] == b"\xff\xd8" and pg.size_mm() == (210, 297), "renkli sayfa JPEG saklanıyor, boyut 210×297 mm",
        str(pg.size_mm()))
sb = scanner.make_page(sahte_sayfa("B", mod="1"), 300)
kontrol(sb.data[:4] == b"\x89PNG" and sb.dpi == 300, "siyah-beyaz sayfa PNG saklanıyor")
pg.rotation = 90
kontrol(pg.size_mm() == (297, 210) and pg.thumb(200).size[0] > pg.thumb(200).size[1], "döndürülünce en-boy yer değiştirdi")
pg.rotation = 0
t0 = time.time()
kucuk = pg.thumb(240)
kontrol(max(kucuk.size) <= 240 and time.time() - t0 < 1.0, "küçük resim hızlı ve doğru boyutta", str(kucuk.size))

p1 = klasor / "cekirdek.pdf"
n = scanner.pages_to_pdf([pg, sb], p1)
d = fitz.open(str(p1))
kontrol(n == 2 and d.page_count == 2, "iki sayfalı PDF")
kontrol(abs(d[0].rect.width - 595.4) < 1 and abs(d[0].rect.height - 842) < 1, "200 dpi A4 tarama → A4 sayfa",
        str(d[0].rect))
kontrol(abs(d[1].rect.width - 1654 / 300 * 72) < 1, "sayfa boyutu taramanın çözünürlüğüne göre", str(d[1].rect))
kontrol(len(d[0].get_images()) == 1 and d.metadata.get("creator") in ("", None, "Dosya Araçları"), "her sayfada tek resim")
pix = d[0].get_pixmap(dpi=40)
r, g, b = pix.pixel(int(300 / 1654 * pix.width), int(700 / 2339 * pix.height))
kontrol(r > 150 and g < 90 and b < 90, "resim doğru yerde (kırmızı kutu solda)", f"{r},{g},{b}")
d.close()

pg.rotation = 90
p2 = klasor / "donuk.pdf"
scanner.pages_to_pdf([pg], p2)
d = fitz.open(str(p2))
kontrol(d[0].rect.width > d[0].rect.height, "döndürülmüş sayfa yatay kaydedildi", str(d[0].rect))
pix = d[0].get_pixmap(dpi=40)
# saat yönünde 90°: soldaki (x=300, y=700) kırmızı kutu sağ üste yakın bir yere gelir → (W − 700·k, 300·k)
k = pix.width / 2339
r, g, b = pix.pixel(int(pix.width - 700 * k), int(300 * k))
kontrol(r > 150 and g < 90 and b < 90, "döndürme yönü doğru (saat yönünde)", f"{r},{g},{b}")
d.close()
pg.rotation = 0

p3 = klasor / "a4.pdf"
kare = scanner.make_page(sahte_sayfa("K", boyut=(1000, 1000)), 100)
scanner.pages_to_pdf([kare], p3, paper="a4")
d = fitz.open(str(p3))
bb = d[0].get_image_rects(d[0].get_images()[0][0])[0]
kontrol(abs(d[0].rect.width - 595.28) < 0.5 and abs(bb.width - bb.height) < 1 and abs(bb.width - 595.28) < 1
        and abs((bb.y0 + bb.y1) / 2 - 841.89 / 2) < 1, "A4'e sığdır: oran korunup ortalandı", str(bb))
d.close()

buyuk = scanner.make_page(sahte_sayfa("Y", renk=(250, 248, 240), boyut=(2480, 3508)), 300)
ya, yb = klasor / "yuksek.pdf", klasor / "kucuk.pdf"
scanner.pages_to_pdf([buyuk], ya, quality="high")
scanner.pages_to_pdf([buyuk], yb, quality="small")
d = fitz.open(str(yb))
kontrol(yb.stat().st_size < ya.stat().st_size and abs(d[0].rect.width - 595.2) < 1,
        "“Küçük dosya” kalitesi dosyayı küçültüyor, sayfa boyutu aynı", f"{ya.stat().st_size} → {yb.stat().st_size}")
d.close()
try:
    scanner.pages_to_pdf([], klasor / "bos.pdf")
    kontrol(False, "boş listede hata")
except scanner.ScanError:
    kontrol(True, "sayfa yokken anlaşılır hata")

resim = klasor / "foto.png"
sahte_sayfa("F", boyut=(800, 600)).save(resim, dpi=(96, 96))
yuklu = scanner.load_file_pages(resim)
kontrol(len(yuklu) == 1 and yuklu[0].dpi == 96 and yuklu[0].width == 800, "resim dosyası sayfa oldu, dpi bilgisi okundu",
        str([(p.width, p.dpi) for p in yuklu]))
yuklu = scanner.load_file_pages(pdf)
kontrol(len(yuklu) == 4 and yuklu[0].dpi == 200, "PDF'in her sayfası tarama sayfası oldu")
kontrol(scanner.describe(Exception("x")).startswith("Tarayıcıyla iletişim"), "bilinmeyen hata anlaşılır yazıyla")


class ComHata(Exception):
    def __init__(self, kod):
        self.hresult = -2147352567
        self.excepinfo = (0, "WIA", "", None, 0, kod - (1 << 32))


kontrol(scanner.describe(ComHata(0x80210003)) == "Belge besleyicide kâğıt yok."
        and scanner.describe(ComHata(0x80210006)).startswith("Tarayıcı şu anda meşgul"), "WIA hata kodları Türkçe açıklanıyor")

# -- gerçek aygıt listesi (yalnızca okur)
try:
    gercek = scanner.list_scanners()
    kontrol(isinstance(gercek, list), f"bu bilgisayardaki tarayıcı listesi okundu ({len(gercek)} aygıt)")
except scanner.ScanError as e:
    gercek = []
    kontrol(True, f"tarama hizmeti kullanılamıyor, anlaşılır hata verildi ({e})")

# -- ekran
tp = scan_page.ScanPage()
kontrol(bekle(lambda: tp._lister is None), "tarayıcı araması bitti")
pompa()
if not gercek:
    kontrol(tp.device.currentData() is None and not tp.scan_btn.isEnabled() and not tp.dialog_btn.isEnabled(),
            "tarayıcı yokken tarama düğmeleri kapalı")
    kontrol(not tp.device_note.isHidden() and "Bağlı tarayıcı bulunamadı" in tp.device_note.text(),
            "tarayıcı yok uyarısı ve ne yapılacağı yazıyor")
kontrol(not tp.save_btn.isEnabled() and tp.file_btn.isEnabled() and tp.open_btn.isHidden(), "boşken kaydet kapalı, dosyadan ekle açık")
goruntu(tp, "tarama_bos.png")

tp.load_files([str(klasor / "yok.docx")])
kontrol("resim ya da PDF değil" in tp.status.text(), "uygun olmayan dosyada uyarı", tp.status.text())
Dosya.ac = [str(resim), str(pdf)]
tp.add_files()
kontrol(tp.worker is not None and not tp.save_btn.isEnabled(), "ekleme sürerken kaydet kapalı")
kontrol(bekle(lambda: tp.worker is None), "dosyadan ekleme bitti")
kontrol(tp.list.count() == 5 and "5 sayfa eklendi" in tp.status.text() and tp.count_lbl.text() == "5 sayfa",
        "1 resim + 4 PDF sayfası eklendi", tp.status.text())
kontrol(tp.dirty and tp.save_btn.isEnabled(), "kaydedilmemiş değişiklik işaretlendi")

# sahte tarayıcı: Tara düğmesinin bütün yolu (ayar aktarımı, sayfaların gelmesi, hata, durdurma)
cagri = {}


def sahte_tara(dev, source, mode, dpi, on_page, cancelled):
    cagri.update(dev=dev, source=source, mode=mode, dpi=dpi)
    for i in range(3):
        if cancelled():
            break
        on_page(scanner.make_page(sahte_sayfa(f"T{i}", renk=(240, 250, 240)), dpi))
    return 3


asil_tara = scanner.scan
scanner.scan = sahte_tara
tp._devices_found([("dev-1", "Deneme Tarayıcı 3000"), ("dev-2", "İkinci Tarayıcı")])
kontrol(tp.scan_btn.isEnabled() and tp.device.count() == 2 and tp.device_note.isHidden(), "tarayıcı bulununca Tara açıldı")
tp.device.setCurrentIndex(1)
tp.source.setCurrentIndex(tp.source.findData("feeder"))
tp.mode.setCurrentIndex(tp.mode.findData("gray"))
tp.dpi.setCurrentIndex(tp.dpi.findData(300))
tp.start_scan()
kontrol(tp.worker is not None and not tp.scan_btn.isEnabled() and not tp.cancel_btn.isHidden(), "tarama sürerken Durdur görünüyor")
kontrol(bekle(lambda: tp.worker is None), "tarama bitti")
kontrol(cagri == {"dev": "dev-2", "source": "feeder", "mode": "gray", "dpi": 300}, "seçilen ayarlar tarayıcıya aktarıldı", str(cagri))
kontrol(tp.list.count() == 8 and "3 sayfa tarandı" in tp.status.text() and tp.cancel_btn.isHidden(), "3 sayfa sıraya eklendi",
        tp.status.text())
kontrol(tp.pages[tp.list.item(7).data(scan_page.ID)].dpi == 300, "taranan sayfa çözünürlüğü kayıtlı")


def hatali(dev, source, mode, dpi, on_page, cancelled):
    on_page(scanner.make_page(sahte_sayfa("H"), dpi))
    raise scanner.ScanError("Kâğıt sıkıştı.")


scanner.scan = hatali
tp.start_scan()
bekle(lambda: tp.worker is None)
kontrol(tp.list.count() == 9 and tp.status.text() == "Kâğıt sıkıştı. (1 sayfa eklendi.)", "hata olunca o ana kadarki sayfa korunuyor",
        tp.status.text())


def beklenmeyen(dev, source, mode, dpi, on_page, cancelled):
    raise ComHata(0x80210005)


scanner.scan = beklenmeyen
tp.start_scan()
bekle(lambda: tp.worker is None)
kontrol(tp.status.text() == "Tarayıcı kapalı ya da bağlı değil." and tp.scan_btn.isEnabled(),
        "sürücü hatası program kapanmadan açıklandı", tp.status.text())
scanner.scan = asil_tara
asil_pencere = scanner.scan_with_dialog
scanner.scan_with_dialog = lambda: None
tp.scan_dialog()
kontrol("iptal" in tp.status.text() and tp.list.count() == 9, "tarayıcı penceresinde iptal")
scanner.scan_with_dialog = lambda: scanner.make_page(sahte_sayfa("P"), 150)
tp.scan_dialog()
kontrol(tp.list.count() == 10 and len(tp.list.selectedItems()) == 1 and tp.list.currentRow() == 9,
        "tarayıcı penceresinden gelen sayfa eklendi ve seçildi")
scanner.scan_with_dialog = asil_pencere


def sira() -> list[int]:
    return [tp.list.item(i).data(scan_page.ID) for i in range(tp.list.count())]


ilk = sira()
tp.list.clearSelection()
tp.list.item(9).setSelected(True)
tp.move(-1)
kontrol(sira()[8] == ilk[9] and sira()[9] == ilk[8] and tp.list.item(8).isSelected(), "sayfa bir öne alındı")
tp.move(1)
kontrol(sira() == ilk, "bir sonraya alındı (eski sıra)")
tp.move(1)
kontrol(sira() == ilk, "sondayken ileri taşıma etkisiz")
tp.list.clearSelection()
tp.list.item(0).setSelected(True)
tp.list.item(1).setSelected(True)
tp.move(1)
kontrol(sira()[:3] == [ilk[2], ilk[0], ilk[1]] and tp.list.item(1).isSelected() and tp.list.item(2).isSelected(),
        "iki sayfa birlikte taşındı", str(sira()[:3]))
tp.move(-1)
kontrol(sira() == ilk, "birlikte geri taşındı")

tp.list.clearSelection()
tp.list.item(0).setSelected(True)
eski = tp.thumbs[ilk[0]].size()
tp.rotate(90)
kontrol(tp.pages[ilk[0]].rotation == 90 and tp.thumbs[ilk[0]].size() == eski.transposed(), "sağa döndürüldü, küçük resim yenilendi")
tp.rotate(-90)
tp.rotate(-90)
kontrol(tp.pages[ilk[0]].rotation == 270, "sola döndürme")
tp.rotate(90)
dlg = tp._preview_dialog(tp.pages[ilk[2]], 3)  # PDF'ten gelen A4 sayfa
kontrol("Sayfa 3" in dlg.windowTitle() and "210 × 297 mm" in dlg.windowTitle(), "büyük önizleme penceresi", dlg.windowTitle())
dlg.deleteLater()

tp.list.clearSelection()
tp.list.item(8).setSelected(True)  # hatalı taramadan kalan sayfa
tp.delete_selected()
kontrol(tp.list.count() == 9 and ilk[8] not in tp.pages and ilk[8] not in tp.thumbs, "seçili sayfa silindi")
tp.list.clearSelection()
tp.list.item(1).setSelected(True)
goruntu(tp, "tarama.png")

Dosya.kaydet = ""
tp.save()
kontrol(tp.saved is None and tp.dirty, "kaydetme penceresinde vazgeçilince bir şey olmadı")
hedef = klasor / "Tarama deneme"
Dosya.kaydet = str(hedef)
tp.paper.setCurrentIndex(tp.paper.findData("a4"))
tp.save()
hedef = hedef.with_name("Tarama deneme.pdf")
kontrol(hedef.exists() and tp.saved == hedef and not tp.dirty, ".pdf uzantısı eklendi, kaydedildi")
kontrol("Kaydedildi: Tarama deneme.pdf — 9 sayfa" in tp.status.text() and not tp.open_btn.isHidden()
        and not tp.ocr_btn.isHidden(), "sonuç ve Aç / Klasörde göster / OCR düğmeleri", tp.status.text())
if hedef.exists():
    d = fitz.open(str(hedef))
    kontrol(d.page_count == 9 and all(abs(min(p.rect.width, p.rect.height) - 595.28) < 0.5 for p in d),
            "PDF 9 sayfa, hepsi A4")
    kontrol(d[0].rect.width > d[0].rect.height and d[1].rect.width < d[1].rect.height, "yatay resim yatay A4, dikler dik A4")
    kontrol(d.metadata.get("title") == "Tarama deneme", "belge başlığı dosya adından")
    d.close()
istek = []
tp.open_tool.connect(lambda t, f: istek.append((t, f)))
tp._to_ocr()
kontrol(istek == [("ocr_pdf", [str(hedef)])], "OCR aracına kaydedilen dosyayla geçiş isteği", str(istek))
tp.open_btn.click()
tp.show_btn.click()
kontrol(acilan[-2:] == [("aç", str(hedef)), ("göster", str(hedef))], "Aç ve Klasörde göster doğru dosyayla", str(acilan[-2:]))
goruntu(tp, "tarama_kayit.png")
from app.settings import settings  # noqa: E402
kayit = settings.get("scan")
kontrol(kayit and kayit.get("dpi") == 300 and kayit.get("paper") == "a4" and kayit.get("folder") == str(klasor),
        "son kullanılan ayarlar hatırlanıyor", str(kayit))

tp.list.clearSelection()
tp.list.item(0).setSelected(True)
tp.rotate(90)
kontrol(tp.dirty and tp.saved is None and tp.open_btn.isHidden(), "kayıttan sonra değişiklik: yeniden kaydedilmeli")
Kutu.cagri.clear()
Kutu.cevap = QMessageBox.No
tp.clear_all()
kontrol(tp.list.count() == 9 and len(Kutu.cagri) == 1, "tümünü sil sorarak; Hayır → silinmedi")
Kutu.cevap = QMessageBox.Yes
tp.clear_all()
kontrol(tp.list.count() == 0 and not tp.pages and not tp.dirty and not tp.save_btn.isEnabled(), "Evet → liste boşaldı")
tp2 = scan_page.ScanPage()
bekle(lambda: tp2._lister is None)
kontrol(tp2.dpi.currentData() == 300 and tp2.mode.currentData() == "gray" and tp2.paper.currentData() == "a4",
        "yeni açılışta önceki ayarlar seçili")
tp.close()
tp2.close()

# ====================================================================== 4) Ana pencereden açılış
print("4) Ana pencereden açılış")
from app.core import TOOLS  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

w = MainWindow()
w.resize(1240, 800)
w.show()
pompa()
for arac, sinif in (("batch_rename", "RenamePage"), ("bookmarks", "BookmarkPage"), ("scan_to_pdf", "ScanPage")):
    kontrol(arac in TOOLS, f"{arac} kayıtlı")
    w.open_tool(arac, [])
    pompa()
    kontrol(type(w.stack.currentWidget()).__name__ == sinif, f"{arac} → {sinif} açıldı", type(w.stack.currentWidget()).__name__)
w.open_tool("bookmarks", [str(cikti)])
pompa()
kontrol(w.stack.currentWidget().count() == 3, "dosyayla açılınca yer imleri yüklendi")
w.open_tool("batch_rename", [str(d1 / "rapor 1.pdf"), str(d1 / "rapor 2.pdf")])
kontrol(w.stack.currentWidget().table.rowCount() == 2, "dosyalarla açılınca liste doldu")
w.stack.currentWidget().back.emit()
pompa()
kontrol(w.stack.currentWidget() is w.home, "“Tüm araçlar” ana sayfaya döndürdü")
tarama = w.custom_pages["scan"]
bekle(lambda: tarama._lister is None)
tarama.open_tool.emit("ocr_pdf", [str(hedef)])
pompa()
kontrol(getattr(w.stack.currentWidget(), "tool", None) is TOOLS["ocr_pdf"], "tarama sonrası OCR aracı dosyayla açıldı")
w.custom_pages["bookmarks"].doc.close()
for p in w.custom_pages.values():
    p.dirty = False
w.close()

print(f"\nÇıktılar: {klasor}")
sys.exit(bitir("Sayfalar"))
