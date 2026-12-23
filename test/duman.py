"""Duman testi: bütün araçlar örnek dosyalarla bir kez çalıştırılır, her aracın ekranı bir kez açılır.

Amaç ayrıntı denetlemek değil, "hiçbir araç bozulmamış mı" sorusuna hızlı yanıt vermektir:
her araç ya çıktı üretmeli ya da anlaşılır bir uyarı vermeli; beklenmeyen hata (çökme) olmamalıdır.

Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 duman.py [çıktı_klasörü] [tam]
  tam → Microsoft Office ve Edge gerektiren araçlar da çalıştırılır (gizli Word/Excel/PowerPoint açılır, daha uzun sürer).
"""
import sys
import time
from pathlib import Path

from ortak import bitir, fitz, gecici, kontrol, ornek_pdf, pompa, uygulama

app = uygulama()

from PIL import Image, ImageDraw  # noqa: E402

from app import core  # noqa: E402
from app.core import TOOLS, Job, execute  # noqa: E402
from app.utils import EXCEL_EXTS, IMAGE_EXTS, PPT_EXTS, WORD_EXTS  # noqa: E402

klasor = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] != "tam" else gecici("da_duman_")
klasor = klasor / time.strftime("calisma_%H%M%S")
klasor.mkdir(parents=True, exist_ok=True)
TAM = "tam" in sys.argv[1:]

beklenmeyen = []
core.log_exception = lambda context: beklenmeyen.append(context) or __import__("traceback").print_exc()

# ---------------------------------------------------------------- örnek dosyalar
g = klasor / "girdi"
g.mkdir()
pdf = ornek_pdf(g / "belge.pdf", 4)
pdf2 = ornek_pdf(g / "ikinci.pdf", 2)
tek = ornek_pdf(g / "tek.pdf", 1)
img = Image.new("RGB", (1200, 800), (245, 245, 240))
c = ImageDraw.Draw(img)
c.rectangle([100, 100, 1100, 700], outline=(20, 60, 140), width=6)
c.text((160, 160), "Deneme resmi", fill=(0, 0, 0))
png, jpg = g / "resim.png", g / "foto.jpg"
img.save(png)
img.save(jpg, quality=92)
# resimli, notlu, boş sayfalı PDF (resim çıkarma, düzleştirme, boş sayfa silme araçları için)
ozel = g / "ozel.pdf"
dd = fitz.open(str(pdf2))
dd[0].insert_image(fitz.Rect(72, 600, 300, 752), filename=str(jpg))
dd[0].add_text_annot(fitz.Point(400, 100), "Deneme notu")
dd.new_page()
dd.save(str(ozel))
dd.close()
# yazısı resim olan PDF (OCR araçları için)
tarama = g / "tarama.pdf"
dd = fitz.open(str(tek))
pix = dd[0].get_pixmap(dpi=200)
dd.close()
dd = fitz.open()
pg = dd.new_page(width=595, height=842)
pg.insert_image(pg.rect, pixmap=pix)
dd.save(str(tarama))
dd.close()
txt = g / "metin.txt"
txt.write_text("Türkçe deneme metni: ğüşıöç İĞÜŞÖÇ\nİkinci satır.\n" * 20, encoding="utf-8")
html = g / "sayfa.html"
html.write_text("<html><meta charset='utf-8'><body><h1>Başlık</h1><p>Deneme sayfası: ğüşıöç</p></body></html>", encoding="utf-8")

import docx  # noqa: E402
import openpyxl  # noqa: E402
from pptx import Presentation  # noqa: E402

docx_yol = g / "yazi.docx"
d = docx.Document()
d.add_heading("Deneme Belgesi", 1)
for i in range(6):
    d.add_paragraph(f"Paragraf {i + 1}: Şube müdürlüğü görüşü olumludur. İğne, çiçek, ölçü.")
d.add_picture(str(png), width=docx.shared.Cm(8))
d.save(str(docx_yol))
xlsx_yol = g / "tablo.xlsx"
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["Ad", "Birim", "Saat"])
for i in range(12):
    ws.append([f"Kişi {i + 1}", "Eğitim", 8 + i])
wb.save(str(xlsx_yol))
pptx_yol = g / "sunum.pptx"
pr = Presentation()
for i in range(2):
    s = pr.slides.add_slide(pr.slide_layouts[5])
    s.shapes.title.text = f"Slayt {i + 1}"
    s.shapes.add_picture(str(jpg), 914400, 1600000, width=4000000)
pr.save(str(pptx_yol))


def girdi(tool):
    """Aracın kabul ettiği türden örnek dosya(lar)."""
    ins = tool.inputs
    if tool.id == "compare":
        return [pdf, pdf2]
    if tool.id == "merge":
        return [pdf, pdf2, png]
    if tool.id in ("ocr_pdf", "ocr_text"):
        return [tarama]
    if tool.id in ("extract_images", "remove_blank", "flatten"):
        return [ozel]
    if tool.id == "qr_read":
        return [qr_resmi] if qr_resmi else [png]
    if tool.id == "compress_ppt":
        return [pptx_yol]
    if tool.id == "compress_office":
        return [docx_yol, xlsx_yol]
    if ".pdf" in ins or "*" in ins:
        return [pdf]
    if ".png" in ins:
        return [png, jpg]
    if ".txt" in ins:
        return [txt]
    if any(e in ins for e in WORD_EXTS):
        return [docx_yol]
    if any(e in ins for e in EXCEL_EXTS):
        return [xlsx_yol]
    if any(e in ins for e in PPT_EXTS):
        return [pptx_yol]
    if ".html" in ins:
        return [html]
    return []


AYAR = {  # varsayılanla çalışamayan araçlar için en az gereken ayarlar
    "split": {"mode": "every", "every": 2},
    "delete_pages": {"pages": "2"},
    "extract_pages": {"pages": "1-2"},
    "redact": {"terms": "Toplantı"},
    "encrypt": {"user_pw": "Deneme123", "user_pw2": "Deneme123"},
    "metadata": {"title": "Deneme başlığı"},
    "header_footer": {"header_center": "Deneme", "footer_right": "{sayfa}"},
    "qr_create": {"kind": "text", "text": "duman testi"},
    "barcode_create": {"text": "DUMAN-123"},
    "crop_image": {"region": [0.1, 0.1, 0.9, 0.9]},
    "office_convert": {"target": "rtf"},
}
ATLA = {"udf_convert", "eyp_open"}  # kendi ayrıntılı testleri var (resmi.py)

# ---------------------------------------------------------------- 1) araçları çalıştır
print("1) Bütün araçlar örnek dosyalarla")
sifreli = None
qr_resmi = None
ozet = {"çıktı": 0, "uyarı": 0, "atlandı": 0}
for tool in sorted(TOOLS.values(), key=lambda t: t.number):
    if tool.custom or not tool.run or tool.id in ATLA:
        continue
    if set(tool.needs) & {"office", "edge"} and not TAM:
        ozet["atlandı"] += 1
        print(f"  – {tool.id}: atlandı (Office/Edge gerektirir; 'tam' ile çalışır)")
        continue
    dosyalar = [] if tool.no_files else girdi(tool)
    if tool.id == "decrypt":
        if sifreli is None:
            kontrol(False, "decrypt: şifreli örnek yok")
            continue
        dosyalar, ayar = [sifreli], {"password": "Deneme123"}
    else:
        ayar = dict(tool.defaults(), **AYAR.get(tool.id, {}))
    if tool.id == "insert_pages":
        ayar.update(what="file", file=str(pdf2))
    if tool.id == "html_to_pdf":
        ayar = dict(tool.defaults())
    hedef = klasor / "cikti" / tool.id
    hedef.mkdir(parents=True)
    once = len(beklenmeyen)
    t0 = time.time()
    sonuc = execute(Job(tool, dosyalar, ayar, out_dir=hedef))
    sure = time.time() - t0
    var = [o for o in sonuc.outputs if Path(o).exists()]
    cokme = len(beklenmeyen) > once
    if var and not sonuc.errors:
        ozet["çıktı"] += 1
        kontrol(not cokme, f"{tool.number:>2} {tool.id}: {len(var)} çıktı ({sure:.1f} sn)")
    else:
        ozet["uyarı"] += 1
        mesaj = "; ".join(m for _f, m in sonuc.errors)[:150] or "çıktı yok"
        kontrol(False, f"{tool.number:>2} {tool.id}: çıktı bekleniyordu", mesaj)
    if tool.id == "encrypt" and var:
        sifreli = Path(var[0])
    if tool.id == "qr_create" and var:
        qr_resmi = Path(var[0])
    if tool.id == "ocr_pdf" and var:
        dd = fitz.open(str(var[0]))
        yazi = dd[0].get_text()
        dd.close()
        kontrol("Belge" in yazi and "Sayfa" in yazi, "   ocr_pdf: resim PDF'in yazısı artık okunuyor", yazi[:60])
    if tool.id == "remove_blank" and var:
        dd = fitz.open(str(var[0]))
        kontrol(dd.page_count == 2, "   remove_blank: boş sayfa silindi (3 → 2)", str(dd.page_count))
        dd.close()
    if tool.id in ("merge", "nup", "page_numbers", "watermark", "header_footer", "compress_pdf", "grayscale_pdf", "pdfa") and var:
        try:
            dd = fitz.open(str(var[0]))
            kontrol(dd.page_count >= 1, f"   {tool.id} çıktısı açılıyor ({dd.page_count} sayfa)")
            dd.close()
        except Exception as e:
            kontrol(False, f"   {tool.id} çıktısı açılamadı", str(e))
kontrol(not beklenmeyen, "hiçbir araçta beklenmeyen hata (çökme) yok", str(beklenmeyen))
print(f"     özet: {ozet}")

# ---------------------------------------------------------------- 2) ekranlar
print("2) Her aracın ekranı açılıyor")
from app.ui import signature  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

signature.SignatureDialog.exec = lambda self: 0
w = MainWindow()
w.resize(1280, 820)
w.show()
pompa()
acilan = 0
for tool in sorted(TOOLS.values(), key=lambda t: t.number):
    if tool.custom == "organize":  # ayrı program (PDF Sayfa Düzenleyici) başlatır; burada açılmaz
        continue
    w.open_tool(tool.id, [])
    pompa(10)
    sayfa = w.stack.currentWidget()
    if sayfa is w.home:
        kontrol(False, f"{tool.id} ekranı açılmadı")
    else:
        acilan += 1
kontrol(acilan == len(TOOLS) - 1, f"{acilan} araç ekranı sorunsuz açıldı", f"{acilan}/{len(TOOLS) - 1}")
w.go_home()
pompa()
for kategori in list(core.CATEGORIES) if hasattr(core, "CATEGORIES") else []:
    w.home.set_category(kategori if isinstance(kategori, str) else kategori[0])
    pompa(5)
kontrol(True, "kategoriler dolaşıldı")
w.home.set_category(None)
w.home.search.setText("qr")
pompa()
w.home.search.setText("")
from app.ui import theme  # noqa: E402

w._apply_theme("dark")
pompa(20)
w._apply_theme("light")
pompa(20)
kontrol(True, "açık ekranlarla tema değişimi (koyu → açık) sorunsuz")
for p in w.custom_pages.values():
    p.dirty = False
w.close()

# ---------------------------------------------------------------- 3) Türkçe harfli klasörde OCR
# Paketlenmiş program "Dosya Araçları" adlı klasörde durur; OCR motoru Türkçe harfli yolu kendi başına açamaz.
print("3) Dil dosyaları Türkçe harfli klasördeyken OCR")
import _winapi  # noqa: E402
import os  # noqa: E402

from app.ops import ocr  # noqa: E402
from app.paths import tessdata_dir  # noqa: E402

asil = tessdata_dir()
turkce = klasor / "Dosya Araçları ığüşöç" / "tessdata"
turkce.parent.mkdir()
_winapi.CreateJunction(str(asil), str(turkce))  # 50 MB'ı kopyalamadan aynı dosyalara Türkçe harfli yol
eski_td, eski_kisa = ocr.tessdata_dir, ocr._short_path


def ocr_dene() -> str:
    dd = fitz.open(str(tarama))
    try:
        return ocr.page_text(dd[0], "tur+eng", 150)
    except Exception as e:
        return f"HATA: {e}"
    finally:
        dd.close()


try:
    ocr.tessdata_dir = lambda: turkce
    arg, gec = ocr.tess_dir(str(turkce))
    kontrol(arg.isascii(), "Tesseract'a verilen yol yalnızca ASCII", arg[-50:])
    yazi = ocr_dene()
    kontrol("Belge" in yazi and "Sayfa" in yazi, f"yazı okundu ({'kısa yol' if gec is None else 'klasöre geçerek'})",
            yazi[:60])
    ocr._short_path = lambda path: None  # kısa ad üretmeyen disk (ör. D:, exFAT) taklidi
    onceki = os.getcwd()
    arg, gec = ocr.tess_dir(str(turkce))
    kontrol(arg == "." and gec == str(turkce), "kısa yol yoksa klasöre geçme yolu seçiliyor", f"{arg} {gec}")
    yazi = ocr_dene()
    kontrol("Belge" in yazi and "Sayfa" in yazi, "yazı okundu (klasöre geçerek)", yazi[:60])
    kontrol(os.getcwd() == onceki, "çalışma klasörü eski yerine döndü", os.getcwd())
finally:
    ocr.tessdata_dir, ocr._short_path = eski_td, eski_kisa
    os.rmdir(turkce)  # yalnız bağlantıyı kaldırır; asıl dil dosyalarına dokunmaz
kontrol(any(asil.glob("*.traineddata")), "asıl dil dosyaları yerinde")

print(f"\nÇıktılar: {klasor}")
sys.exit(bitir("Duman testi"))
