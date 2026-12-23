"""Testlerin ortak altyapısı: pencere açmadan (offscreen) çalışma, geçici ayar klasörü, örnek dosyalar.

Gerçek kullanıcı ayarlarına (%APPDATA%\\DosyaAraclari) dokunulmaz: APPDATA geçici bir klasöre yönlendirilir.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ["APPDATA"] = tempfile.mkdtemp(prefix="da_test_appdata_")
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

import faulthandler  # noqa: E402

import pymupdf as fitz  # noqa: E402

# Test bir pencerede takılırsa sonsuza dek beklemesin: süre dolunca nerede kaldığını yazıp çıkar.
faulthandler.dump_traceback_later(int(os.environ.get("DA_TEST_SURE", "150")), exit=True)

_app = None
SONUC = {"gecti": 0, "kaldi": 0, "hatalar": []}


def uygulama():
    """Tek QApplication (tema uygulanmış, araçlar kayıtlı)."""
    global _app
    if _app is None:
        from app.single import make_app
        _app = make_app("Dosya Araçları", "test.dosyaaraclari")

        def hata(etype, value, tb):  # uygulamanın hata penceresi testte bekletmesin: yaz ve çık
            import traceback
            traceback.print_exception(etype, value, tb)
            sys.stdout.flush()
            os._exit(3)

        sys.excepthook = hata
        from app.ops import load_all
        load_all()
        from app.ui import theme
        theme.apply(_app, "light")
    return _app


def pompa(n: int = 20, bekle: float = 0.0):
    """Bekleyen arayüz olaylarını işler. Gerçek programdaki olay döngüsü gibi, 'sonra sil' (deleteLater)
    isteklerini de yerine getirir; yoksa kaldırılmış pencere parçaları testte ekranda kalır."""
    import time

    from PySide6.QtCore import QCoreApplication, QEvent
    app = uygulama()

    def tur():
        for _ in range(n):
            app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()

    tur()
    if bekle:
        time.sleep(bekle)
        tur()


def gecici(ad: str = "da_test_") -> Path:
    return Path(tempfile.mkdtemp(prefix=ad))


def ornek_pdf(yol: Path, sayfa: int = 3, donuk: bool = False) -> Path:
    """Türkçe yazılı, gömülü Arial yazı tipli örnek PDF."""
    from app.paths import font_file
    d = fitz.open()
    for i in range(sayfa):
        pg = d.new_page()
        yatay = donuk and i == 1  # yatay (90° döndürülmüş) sayfa: yazı ekranda dik okunur
        if yatay:
            pg.set_rotation(90)
        m = pg.derotation_matrix
        pg.insert_font(fontname="F0", fontfile=font_file("arial"))
        pg.insert_font(fontname="F1", fontfile=font_file("arial_bold"))
        pg.insert_text(fitz.Point(72, 90) * m, f"Örnek Belge — Sayfa {i + 1}", fontsize=20, fontname="F1",
                       rotate=pg.rotation)
        satirlar = ["Sayın ilgili, bu belge deneme amacıyla hazırlanmıştır.",
                    "Toplantı tarihi 15.01.2027 olarak belirlenmiştir.",
                    "Katılımcı sayısı 42 kişidir; ücret 1.250,00 TL'dir.",
                    "Şube müdürlüğü görüşü olumludur. İğne, çiçek, ölçü."]
        for k in range(16):
            pg.insert_text(fitz.Point(72, 140 + k * 24) * m, satirlar[k % len(satirlar)], fontsize=12,
                           fontname="F0", rotate=pg.rotation)
        kutu = fitz.Rect(72, 520, 520, 580) if yatay else fitz.Rect(72, 560, 520, 700)
        pg.draw_rect(kutu * m, color=(0.2, 0.4, 0.8), width=1.5)
    d.set_toc([[1, "Giriş", 1], [1, "Bölüm 2", min(2, sayfa)], [2, "Alt başlık", min(2, sayfa)]] if sayfa > 1
              else [[1, "Giriş", 1]])
    d.save(str(yol))
    d.close()
    return yol


def kontrol(kosul: bool, ad: str, ayrinti: str = ""):
    if kosul:
        SONUC["gecti"] += 1
        print(f"  ✓ {ad}")
    else:
        SONUC["kaldi"] += 1
        SONUC["hatalar"].append(ad)
        print(f"  ✗ {ad}  {ayrinti}")


def bitir(baslik: str = "") -> int:
    g, k = SONUC["gecti"], SONUC["kaldi"]
    print(f"\n{baslik} sonuç: {g}/{g + k} geçti" + (f" — KALANLAR: {', '.join(SONUC['hatalar'])}" if k else ""))
    return 1 if k else 0
