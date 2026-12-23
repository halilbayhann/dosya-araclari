"""Pratik araçların testleri: QR kod/barkod oluşturma ve okuma, PDF/A, toplu yeniden adlandırma, yer imleri.

Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 pratik.py [çıktı_klasörü]
"""
import os
import sys
import time
from pathlib import Path

from ortak import bitir, fitz, gecici, kontrol, ornek_pdf, uygulama

uygulama()

from PIL import Image  # noqa: E402

from app import outline, renamer  # noqa: E402
from app.core import TOOLS, Job, execute  # noqa: E402
from app.ops import utility  # noqa: E402
from app.paths import font_file  # noqa: E402

klasor = Path(sys.argv[1]) if len(sys.argv) > 1 else gecici("da_pratik_")
klasor = klasor / time.strftime("calisma_%H%M%S")  # her çalıştırma kendi boş klasöründe
klasor.mkdir(parents=True, exist_ok=True)


def calistir(arac: str, dosyalar, hedef: Path, **ayar):
    hedef.mkdir(parents=True, exist_ok=True)
    gunluk = []
    sonuc = execute(Job(TOOLS[arac], dosyalar, ayar, out_dir=hedef, on_log=gunluk.append))
    return sonuc, gunluk


def oku(yol: Path):
    return utility.read_codes(Image.open(yol))


print("1) QR kod içerikleri")
kontrol(utility.qr_payload({"kind": "url", "url": "ornek.gov.tr/a"}) == "https://ornek.gov.tr/a", "bağlantıya https eklendi")
kontrol(utility.qr_payload({"kind": "url", "url": "http://x.tr"}) == "http://x.tr", "var olan şema korunuyor")
kontrol(utility.qr_payload({"kind": "wifi", "ssid": "Hastane;Misafir", "wifi_pass": 'a:b"c', "wifi_sec": "WPA"})
        == 'WIFI:T:WPA;S:Hastane\\;Misafir;P:a\\:b\\"c;;', "Wi-Fi içeriği ve özel karakter kaçışı")
kontrol(utility.qr_payload({"kind": "wifi", "ssid": "Acik", "wifi_sec": "nopass", "wifi_pass": "x"}) == "WIFI:T:nopass;S:Acik;;",
        "parolasız Wi-Fi")
vc = utility.qr_payload({"kind": "vcard", "v_name": "Ayşe Gül Örnek", "v_org": "Örnek DH", "v_phone": "0555 000 00 00"})
kontrol("N:Örnek;Ayşe Gül;;;" in vc and "FN:Ayşe Gül Örnek" in vc and "ORG:Örnek DH" in vc and vc.endswith("END:VCARD"),
        "kartvizit içeriği")
kontrol(utility.qr_payload({"kind": "mail", "m_to": "a@b.tr", "m_subject": "Eğitim planı"})
        == "mailto:a@b.tr?subject=E%C4%9Fitim%20plan%C4%B1", "e-posta içeriği")
kontrol(utility.qr_payload({"kind": "tel", "phone": "+90 (555) 000 00 00"}) == "tel:+905550000000", "telefon içeriği")
kontrol(utility.qr_payload({"kind": "wifi", "ssid": ""}) == "", "eksik bilgiyle içerik boş")

print("2) QR kod oluşturma")
METIN = "Örnek DH eğitim birimi — ğüşıöç İĞÜŞÖÇ 2027"
s, g = calistir("qr_create", [], klasor / "qr", kind="text", text=METIN, caption="Okutunuz: çğış", name="deneme")
kontrol(not s.errors and len(s.outputs) == 1 and s.outputs[0].name == "deneme.png", "PNG üretildi", str(s.errors))
if s.outputs:
    r = oku(s.outputs[0])
    kontrol(r == [("QR Code", METIN)], "PNG geri okundu, Türkçe harfler doğru", str(r))
    im = Image.open(s.outputs[0])
    kontrol(700 <= im.width <= 800 and im.height > im.width, "boyut istenen genişlikte, altında yazı alanı var", str(im.size))
s, g = calistir("qr_create", [], klasor / "qr", kind="url", url="ornek.gov.tr", format="svg", color="#1A3A8F")
svg = s.outputs[0].read_text(encoding="utf-8") if s.outputs else ""
kontrol(not s.errors and svg.startswith("<svg") and 'fill="#1A3A8F"' in svg and svg.count("<rect") > 40, "SVG üretildi",
        str(s.errors))
s, g = calistir("qr_create", [], klasor / "qr", kind="text", text=METIN, format="pdf", width_mm=40, caption="Alt yazı ğü")
if s.outputs:
    d = fitz.open(str(s.outputs[0]))
    kontrol(abs(d[0].rect.width - 40 * 72 / 25.4) < 0.5 and "Alt yazı ğü" in d[0].get_text(), "PDF: 40 mm genişlik ve alt yazı")
    pix = d[0].get_pixmap(dpi=300)
    r = utility.read_codes(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    kontrol(r == [("QR Code", METIN)], "PDF'teki vektör kod okunuyor", str(r))
    d.close()
else:
    kontrol(False, "PDF üretildi", str(s.errors))
s, g = calistir("qr_create", [], klasor / "qr", kind="text", text="düşük karşıtlık", color="#EEEEEE", background="#FFFFFF")
kontrol(any("okunamadı" in x for x in g), "okunamayan renk seçimi uyarı verdi", str(g))
s, g = calistir("qr_create", [], klasor / "qr", kind="text", text="")
kontrol(len(s.errors) == 1 and "içeriğini yazın" in s.errors[0][1], "boş içerik anlaşılır hata verdi", str(s.errors))
img, bilgi = utility.preview_qr({"kind": "text", "text": METIN, "ec": "H"})
kontrol(img is not None and not img.isNull() and "modül" in bilgi, "canlı önizleme", bilgi)
img, bilgi = utility.preview_qr({"kind": "url", "url": ""})
kontrol(img is None and "yazın" in bilgi, "içerik yokken önizleme açıklaması")
buyuk = "x" * 5000
s, g = calistir("qr_create", [], klasor / "qr", kind="text", text=buyuk)
kontrol(len(s.errors) == 1, "çok uzun içerik hata verdi (çökmedi)", str(s.errors)[:120])

print("3) Barkod oluşturma")
for tur, icerik, beklenen in (("Code128", "DMB-2026-00042", "DMB-2026-00042"), ("EAN13", "869000000001", "8690000000012"),
                              ("Code39", "ABC-123", "ABC-123"), ("ITF", "12345678", "12345678"),
                              ("DataMatrix", "Karekod çğ", "Karekod çğ"), ("PDF417", "Uzun içerik 123", "Uzun içerik 123")):
    s, g = calistir("barcode_create", [], klasor / "barkod", symbol=tur, text=icerik)
    r = oku(s.outputs[0]) if s.outputs else []
    kontrol(not s.errors and [x[1] for x in r] == [beklenen], f"{tur}: üretildi ve geri okundu", f"{r} {s.errors}")
s, g = calistir("barcode_create", [], klasor / "barkod", symbol="EAN13", text="abc")
kontrol(len(s.errors) == 1 and "12 ya da 13 rakam" in s.errors[0][1], "hatalı EAN-13 anlaşılır hata", str(s.errors))
s, g = calistir("barcode_create", [], klasor / "barkod", symbol="Code128", text="DMB-7", format="pdf", show_text=True)
if s.outputs:
    d = fitz.open(str(s.outputs[0]))
    pix = d[0].get_pixmap(dpi=300)
    r = utility.read_codes(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
    kontrol([x[1] for x in r] == ["DMB-7"] and "DMB-7" in d[0].get_text(), "barkod PDF'i okunuyor, altında yazısı var", str(r))
    d.close()
img, bilgi = utility.preview_barcode({"symbol": "Code128", "text": "ABC", "show_text": True, "ratio": 30})
kontrol(img is not None and img.width() > img.height(), "barkod önizlemesi (yatay)")

print("4) QR kod / barkod okuma")
qr_png = klasor / "qr" / "deneme.png"
belge = fitz.open()
pg = belge.new_page()
pg.insert_text((72, 80), "Dogrulama kodu asagidadir", fontsize=12)
pg.insert_image(fitz.Rect(400, 650, 520, 790), filename=str(qr_png))
pg2 = belge.new_page()
pg2.insert_image(fitz.Rect(72, 72, 372, 150), filename=str(next((klasor / "barkod").glob("barkod_DMB-2026*.png"))))
kodlu = klasor / "kodlu.pdf"
belge.save(str(kodlu))
belge.close()
s, g = calistir("qr_read", [kodlu, qr_png], klasor / "oku", output="csv")
csv_ = s.outputs[0].read_text(encoding="utf-8-sig") if s.outputs else ""
kontrol(not s.errors and "kodlu.pdf;1;QR Code;" + METIN in csv_ and "kodlu.pdf;2;Code 128;DMB-2026-00042" in csv_
        and "deneme.png;;QR Code;" in csv_, "PDF sayfalarındaki ve resimdeki kodlar listelendi", csv_[:300] + str(s.errors))
s, g = calistir("qr_read", [kodlu], klasor / "oku", output="txt", pages="2")
txt = s.outputs[0].read_text(encoding="utf-8-sig") if s.outputs else ""
kontrol("DMB-2026-00042" in txt and METIN not in txt, "sayfa seçimi çalışıyor")
bos = ornek_pdf(klasor / "kodsuz.pdf", 1)
s, g = calistir("qr_read", [bos], klasor / "oku")
kontrol(len(s.errors) == 1 and "bulunamadı" in s.errors[0][1], "kod yoksa anlaşılır bildirim")

print("5) PDF/A")
gomulu = ornek_pdf(klasor / "gomulu.pdf", 2)
d = fitz.open(str(gomulu))
d[0].add_text_annot((300, 300), "not")
d.set_metadata({"title": "Örnek Başlık", "author": "Deneme"})
d.save(str(klasor / "gomulu2.pdf"))
d.close()
import pikepdf  # noqa: E402

with pikepdf.open(str(klasor / "gomulu2.pdf")) as p:
    p.Root["/OpenAction"] = pikepdf.Dictionary(S=pikepdf.Name.JavaScript, JS=pikepdf.String("app.alert('x')"))
    p.Root["/Names"] = pikepdf.Dictionary(JavaScript=pikepdf.Dictionary(Names=pikepdf.Array()))
    p.attachments["ek.txt"] = b"ek"
    p.save(str(klasor / "betikli.pdf"))
s, g = calistir("pdfa", [klasor / "betikli.pdf"], klasor / "pdfa")
kontrol(not s.errors and len(s.outputs) == 1 and s.outputs[0].name == "betikli_pdfa.pdf", "PDF/A çıktısı üretildi", str(s.errors))
if s.outputs:
    with pikepdf.open(str(s.outputs[0])) as p:
        oi = p.Root.get("/OutputIntents")
        kontrol(oi is not None and str(oi[0]["/S"]) == "/GTS_PDFA1" and int(oi[0]["/DestOutputProfile"]["/N"]) == 3
                and len(oi[0]["/DestOutputProfile"].read_bytes()) > 300, "sRGB renk profili (çıktı amacı) eklendi")
        xmp = p.Root["/Metadata"].read_bytes().decode("utf-8", "replace")
        kontrol("pdfaid:part" in xmp and ">2<" in xmp.replace('"2"', ">2<") and "conformance" in xmp, "PDF/A-2b kimlik bilgisi (XMP)")
        with p.open_metadata() as meta:
            kontrol(meta.get("pdfaid:part") == "2" and meta.get("pdfaid:conformance") == "B"
                    and meta.get("dc:title") == "Örnek Başlık", "XMP: bölüm 2, uygunluk B, başlık korundu",
                    f"{meta.get('pdfaid:part')} {meta.get('dc:title')}")
        kontrol("/OpenAction" not in p.Root and "/JavaScript" not in p.Root.get("/Names", {}), "betikler kaldırıldı")
        kontrol(len(p.attachments) == 0, "ekli dosya kaldırıldı")
        kontrol(str(p.docinfo.get("/Title", "")) == "Örnek Başlık", "belge bilgisi XMP ile uyumlu")
    d = fitz.open(str(s.outputs[0]))
    kontrol(d.page_count == 2 and "Toplantı tarihi" in d[0].get_text().replace("\u00a0", " "), "içerik korundu")
    kontrol(all(a.flags & 4 for a in d[0].annots()), "açıklamalar yazdırılabilir işaretli")
    d.close()
    kontrol(any("Resmî doğrulama yapılmadı" in x for x in g), "resmî doğrulama yapılmadığı günlükte")
gomusuz = klasor / "gomusuz.pdf"
d = fitz.open()
d.new_page().insert_text((72, 100), "Helvetica ile yazildi (gomulu degil)", fontsize=12)
ornek = fitz.open(str(gomulu))
d.insert_pdf(ornek)
ornek.close()
d.save(str(gomusuz))
d.close()
s, g = calistir("pdfa", [gomusuz], klasor / "pdfa")
kontrol(len(s.errors) == 1 and "gömülmemiş yazı tipleri" in s.errors[0][1] and "Helvetica" in s.errors[0][1]
        and not s.outputs, "gömülü olmayan yazı tipinde durdu ve nedenini açıkladı", str(s.errors)[:200])
s, g = calistir("pdfa", [gomusuz], klasor / "pdfa", fonts="raster", dpi=150)
kontrol(not s.errors and len(s.outputs) == 1, "resme çevirme seçeneğiyle üretildi", str(s.errors))
if s.outputs:
    d = fitz.open(str(s.outputs[0]))
    kontrol(d.page_count == 3 and not d[0].get_text().strip() and len(d[0].get_images()) == 1
            and "Toplantı" in d[1].get_text(), "yalnızca sorunlu sayfa resme çevrildi, ötekiler yazı olarak kaldı")
    kontrol(not any(f[1] == "n/a" and f[2] != "Type3" for pg_ in d for f in pg_.get_fonts(full=True)),
            "çıktıda gömülü olmayan yazı tipi kalmadı")
    d.close()
    kontrol(any("resme çevrildi" in x for x in g), "resme çevrilen sayfa günlükte bildirildi")

print("6) Toplu yeniden adlandırma")
R = renamer.Rules
ad = klasor / "ad"
ad.mkdir(exist_ok=True)
for eski in ad.iterdir():
    eski.unlink()
adlar = ["Rapor 10.pdf", "Rapor 2.pdf", "rapor 1.PDF", "İzin Çizelgesi.xlsx", "ığdır şube.txt"]
for i, n in enumerate(adlar):
    (ad / n).write_text(n, encoding="utf-8")
    os.utime(ad / n, (time.time() - 86400 * (5 - i), time.time() - 86400 * (5 - i)))
dosyalar = [ad / n for n in adlar]
kontrol(renamer.tr_upper("ığdır iş") == "IĞDIR İŞ" and renamer.tr_lower("IĞDIR İŞ") == "ığdır iş"
        and renamer.tr_title("ığdır İŞ yeri") == "Iğdır İş Yeri", "Türkçe büyük/küçük harf (ı-I, i-İ)")
p = renamer.plan(dosyalar, R(pattern="Belge_{n}", sort="name", digits=2))
kontrol([r.new_name for r in p] == ["Belge_01.xlsx", "Belge_02.txt", "Belge_03.PDF", "Belge_04.pdf", "Belge_05.pdf"]
        or [r.src.name for r in p][:3] == ["ığdır şube.txt", "İzin Çizelgesi.xlsx", "rapor 1.PDF"],
        "ada göre doğal sıralama + numara", str([(r.src.name, r.new_name) for r in p]))
sirali = [r.src.name for r in p]
kontrol(sirali.index("rapor 1.PDF") < sirali.index("Rapor 2.pdf") < sirali.index("Rapor 10.pdf"),
        "doğal sıra: 1, 2, 10 (1, 10, 2 değil)", str(sirali))
p = renamer.plan(dosyalar, R(find="rapor", replace="Tutanak", lower_ext=True))
kontrol({r.new_name for r in p} >= {"Tutanak 10.pdf", "Tutanak 2.pdf", "Tutanak 1.pdf"}, "bul-değiştir (harf duyarsız) + uzantı küçük")
kontrol(sum(r.status == "same" for r in p) == 2, "değişmeyen dosyalar işaretlendi")
p = renamer.plan(dosyalar, R(case="upper", plain_tr=True, spaces="underscore"))
kontrol({r.new_name for r in p} >= {"IZIN_CIZELGESI.xlsx", "IGDIR_SUBE.txt"}, "Türkçe sadeleştirme + büyük harf + alt çizgi",
        str([r.new_name for r in p]))
p = renamer.plan(dosyalar, R(pattern="{tarih} {ad}", date_format="tr"))
kontrol(all(len(r.new_name) > 11 and r.new_name[2] == "." and r.new_name[5] == "." for r in p), "dosya tarihi eklendi")
p = renamer.plan(dosyalar, R(pattern="Ayni"))
kontrol(sum(r.status == "error" for r in p) >= 2 and "birden çok" in p[0].message, "aynı ada düşen dosyalar engellendi",
        str([(r.new_name, r.status) for r in p]))
p = renamer.plan(dosyalar, R(pattern="a:b?{n}"))
kontrol(all(r.status == "error" and "Geçersiz karakter" in r.message for r in p), "geçersiz karakter yakalandı")
p = renamer.plan(dosyalar, R(pattern="CON"))
kontrol(all(r.status == "error" for r in p), "Windows'un ayırdığı ad yakalandı")
p = renamer.plan(dosyalar, R(find="(", replace="x", regex=True))
kontrol(all(r.status == "error" and "Düzenli ifade" in r.message for r in p), "hatalı düzenli ifade çökmedi")
(ad / "Mevcut.pdf").write_text("var", encoding="utf-8")
p = renamer.plan([ad / "Rapor 2.pdf"], R(pattern="Mevcut"))
kontrol(p[0].status == "error" and "zaten var" in p[0].message, "var olan dosyanın üzerine yazma engellendi")
(ad / "Mevcut.pdf").unlink()
# uygulama + geri alma
p = renamer.plan(dosyalar, R(pattern="Dosya {n}", sort="name", digits=2, lower_ext=True))
s_ = renamer.apply(p)
simdi = sorted(x.name for x in ad.iterdir())
kontrol(len(s_.renamed) == 5 and not s_.failed and simdi == [f"Dosya 0{i}.{e}" for i, e in
                                                              ((1, "txt"), (2, "xlsx"), (3, "pdf"), (4, "pdf"), (5, "pdf"))],
        "5 dosya yeniden adlandırıldı", str(simdi))
kontrol(not any(x.name.startswith(".~") for x in ad.iterdir()), "geçici ad kalmadı")
g_ = renamer.undo_last()
kontrol(len(g_.renamed) == 5 and sorted(x.name for x in ad.iterdir()) == sorted(adlar), "geri alındı: özgün adlar döndü",
        str(sorted(x.name for x in ad.iterdir())))
kontrol((ad / "İzin Çizelgesi.xlsx").read_text(encoding="utf-8") == "İzin Çizelgesi.xlsx", "dosya içerikleri karışmadı")
# adların yer değiştirmesi (a→b, b→a)
(ad / "a.txt").write_text("A", encoding="utf-8")
(ad / "b.txt").write_text("B", encoding="utf-8")
takas = [renamer.Row(ad / "a.txt", "b.txt"), renamer.Row(ad / "b.txt", "a.txt")]
s_ = renamer.apply(takas)
kontrol(len(s_.renamed) == 2 and (ad / "a.txt").read_text() == "B" and (ad / "b.txt").read_text() == "A",
        "iki dosyanın adı takas edildi")
# yalnız harf büyüklüğü değişimi
p = renamer.plan([ad / "rapor 1.PDF"], R(lower_ext=True))
s_ = renamer.apply(p)
kontrol(len(s_.renamed) == 1 and "rapor 1.pdf" in [x.name for x in ad.iterdir()], "yalnız uzantı harfi değişimi (PDF→pdf)")

print("7) Yer imleri")
bel = fitz.open()
F0, F1 = font_file("arial"), font_file("arial_bold")
icerik = [("1. GİRİŞ", 18, True), ("Bu bölümde amaç anlatılır.", 11, False), ("1.1 Kapsam", 14, True),
          ("Kapsam yazısı burada.", 11, False), ("2. YÖNTEM", 18, True), ("Yöntem yazısı.", 11, False),
          ("2.1 Veri Toplama", 14, True), ("Veriler şöyle toplandı.", 11, False), ("3. SONUÇ", 18, True)]
y = 90
sayfa = bel.new_page()
sayfa.insert_font(fontname="F0", fontfile=F0)
sayfa.insert_font(fontname="F1", fontfile=F1)
for k, (yazi, boyut, kalin) in enumerate(icerik):
    if k in (4, 8):
        sayfa = bel.new_page()
        sayfa.insert_font(fontname="F0", fontfile=F0)
        sayfa.insert_font(fontname="F1", fontfile=F1)
        y = 90
    sayfa.insert_text((72, y), yazi, fontsize=boyut, fontname="F1" if kalin else "F0")
    y += 40
    for j in range(8 if not kalin else 0):
        sayfa.insert_text((72, y), "Gövde satırı: örnek açıklama metni devam ediyor.", fontsize=11, fontname="F0")
        y += 16
    for pg_ in [sayfa]:
        pass
for pg_ in bel:
    pg_.insert_font(fontname="F0", fontfile=F0)
    pg_.insert_text((72, 800), "Kurum adı — alt bilgi", fontsize=11, fontname="F0")
basliksiz = klasor / "basliklar.pdf"
bel.save(str(basliksiz))
bulunan = outline.detect_headings(bel)
bel.close()
ozet = [(b["level"], b["title"], b["page"]) for b in bulunan]
kontrol(ozet == [(1, "1. GİRİŞ", 1), (2, "1.1 Kapsam", 1), (1, "2. YÖNTEM", 2), (2, "2.1 Veri Toplama", 2), (1, "3. SONUÇ", 3)],
        "başlıklar düzeyleriyle bulundu", str(ozet))
kontrol(not any("alt bilgi" in b["title"] or "Gövde" in b["title"] for b in bulunan), "gövde ve alt bilgi başlık sayılmadı")
hedef = klasor / "yerimli.pdf"
n = outline.save_with_toc(basliksiz, hedef, bulunan)
d = fitz.open(str(hedef))
kontrol(n == 5 and [x[:3] for x in d.get_toc()] == [list(o) for o in ozet], "yer imleri PDF'e yazıldı", str(d.get_toc()))
ayr = d.get_toc(simple=False)
kontrol(abs(ayr[2][3]["to"].y - (90 - 18 * 0.9 - 12)) < 14, "yer imi başlığın biraz üstüne götürüyor",
        str(ayr[2][3].get("to")))
okunan = outline.read_toc(d)
d.close()
okunan[1]["title"] = "Kapsam (düzeltildi)"
okunan.append({"level": 5, "title": "  Ek  bölüm ", "page": 99})
okunan.insert(0, {"level": 3, "title": "Kapak", "page": 0})
duz = outline.normalize(okunan, 3)
kontrol(duz[0]["level"] == 1 and duz[0]["page"] == 1 and duz[-1]["level"] == 2 and duz[-1]["page"] == 3
        and duz[-1]["title"] == "Ek bölüm", "düzey ve sayfa numaraları geçerli aralığa çekildi",
        str([(x["level"], x["title"], x["page"]) for x in duz]))
hedef2 = klasor / "yerimli2.pdf"
outline.save_with_toc(hedef, hedef2, okunan)
d = fitz.open(str(hedef2))
t2 = d.get_toc(simple=False)
kontrol([x[1] for x in t2] == ["Kapak", "1. GİRİŞ", "Kapsam (düzeltildi)", "2. YÖNTEM", "2.1 Veri Toplama", "3. SONUÇ", "Ek bölüm"],
        "düzenlenen yer imleri kaydedildi", str([x[1] for x in t2]))
kontrol(abs(t2[3][3]["to"].y - ayr[2][3]["to"].y) < 1.0, "değişmeyen yer imlerinin sayfa içi konumu korundu",
        f"{t2[3][3].get('to')} / {ayr[2][3].get('to')}")
d.close()
outline.save_with_toc(hedef, klasor / "yerimsiz.pdf", [])
d = fitz.open(str(klasor / "yerimsiz.pdf"))
kontrol(d.get_toc() == [], "tüm yer imleri silinebildi")
d.close()
yatay = ornek_pdf(klasor / "yatay.pdf", 3, donuk=True)
d = fitz.open(str(yatay))
by = outline.detect_headings(d)
kontrol(len(by) == 3 and by[1]["page"] == 2 and "Sayfa 2" in by[1]["title"], "yatay (döndürülmüş) sayfada başlık bulundu",
        str([(b["title"], b["page"]) for b in by]))
d.close()

sys.exit(bitir("Pratik araçlar"))
