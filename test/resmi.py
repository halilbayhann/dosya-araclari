"""Resmî yazışma testleri: UYAP belgesi (UDF) ve e-Yazışma Paketi (EYP).

UDF için gerçek örnek yoktur; test, biçim tanımına göre üretilmiş örnek dosyayla çalışır.
EYP için örnek paket üretilir; bilgisayarda gerçek bir .eyp varsa (ikinci parametre) o da yalnızca okunarak denenir.

Kullanım: cd test; ..\\.venv\\Scripts\\python.exe -X utf8 resmi.py [çıktı_klasörü] [gerçek.eyp]
"""
import base64
import re
import sys
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from ortak import bitir, fitz, gecici, kontrol, uygulama

uygulama()

from app import office  # noqa: E402
from app.core import TOOLS, Job, ToolError, execute  # noqa: E402
from app.ops import official  # noqa: E402

klasor = Path(sys.argv[1]) if len(sys.argv) > 1 else gecici("da_resmi_")
klasor = klasor / time.strftime("calisma_%H%M%S")  # her çalıştırma kendi boş klasöründe (ad çakışması olmasın)
klasor.mkdir(parents=True, exist_ok=True)
gercek = Path(sys.argv[2]) if len(sys.argv) > 2 else None


def calistir(arac: str, dosya: Path, hedef: Path, **ayar):
    hedef.mkdir(parents=True, exist_ok=True)
    gunluk = []
    sonuc = execute(Job(TOOLS[arac], [dosya], ayar, out_dir=hedef, on_log=gunluk.append))
    return sonuc, gunluk


# ---------------------------------------------------------------- örnek UDF üret
def kucuk_png() -> bytes:
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 30), False)
    pix.clear_with(200)
    return pix.tobytes("png")


class UdfYaz:
    def __init__(self):
        self.metin = ""

    def p(self, yazi: str, **o) -> str:
        bas = len(self.metin.encode("utf-16-le")) // 2
        self.metin += yazi
        uz = len(yazi.encode("utf-16-le")) // 2
        ek = "".join(f' {k}="{v}"' for k, v in o.items())
        return f'<content startOffset="{bas}" length="{uz}"{ek} />'

    def ozel(self, etiket: str, yazi: str, **o) -> str:
        return self.p(yazi, **o).replace("<content", "<" + etiket)


def ornek_udf(yol: Path) -> Path:
    y = UdfYaz()
    ust = ('<header><paragraph Alignment="1">'
           + y.p("T.C. ÖRNEK ASLİYE HUKUK MAHKEMESİ\n", bold="true", size="10") + "</paragraph></header>")
    govde = []
    govde.append('<paragraph Alignment="1">' + y.p("DURUŞMA TUTANAĞI 😀\n", bold="true", size="14",
                                                    family="Times New Roman") + "</paragraph>")
    govde.append('<paragraph Alignment="0">' + y.p("ESAS NO", bold="true") + y.ozel("tab", "\t")
                 + y.p(": 2026/123 Esas\n") + "</paragraph>")
    govde.append('<paragraph Alignment="3" FirstLineIndent="36.0" SpaceBelow="6.0" LineSpacing="0.5">'
                 + y.p("Davacı vekili ")
                 + y.p("Av. Örnek Kişi", bold="true", underline="true")
                 + y.p(" söz aldı: ", italic="true")
                 + y.p("Dilekçemizi tekrar ederiz; öğrenci, çiçek, ığdır, şüphe, İSTANBUL & <ANKARA>.\n",
                       foreground="-65536")
                 + "</paragraph>")
    for i, s in enumerate(["Birinci madde", "İkinci madde"]):
        govde.append('<paragraph Numbered="true" ListId="1" ListLevel="0" NumberType="NUMBER_TYPE_NUMBER_DOT">'
                     + y.p(s + "\n") + "</paragraph>")
    govde.append('<paragraph Bulleted="true" ListLevel="0">' + y.p("Madde imli satır\n") + "</paragraph>")
    tablo = '<table tableName="t1" columnCount="2" columnSpans="100,300" border="borderCell">'
    for a, b in (("Sıra", "Açıklama"), ("1", "Keşif gideri ödendi")):
        tablo += ("<row><cell><paragraph>" + y.p(a + "\n", bold="true") + "</paragraph></cell><cell><paragraph>"
                  + y.p(b + "\n") + "</paragraph></cell></row>")
    tablo += "</table>"
    govde.append(tablo)
    resim = base64.b64encode(kucuk_png()).decode()
    govde.append('<paragraph Alignment="2"><image imageData="' + resim + '" width="60" height="30" '
                 + y.ozel("x", "\ufffc").split("<x", 1)[1].rstrip(" />") + " />"
                 + y.p("\n") + "</paragraph>")
    govde.append('<paragraph Alignment="2" resolver="imza">' + y.p("Hâkim 12345\n") + "</paragraph>")
    alt = '<footer><paragraph Alignment="1">' + y.p("Sayfa altı notu\n", size="8") + "</paragraph></footer>"
    xml = ('<?xml version="1.0" encoding="UTF-8" ?>\n<template format_id="1.8">\n<content><![CDATA[' + y.metin
           + "]]></content>\n<properties><pageFormat mediaSizeName=\"1\" leftMargin=\"70.87\" rightMargin=\"56.69\" "
             "topMargin=\"56.69\" bottomMargin=\"56.69\" paperOrientation=\"1\" /></properties>\n"
           + '<elements resolver="hvl-default">' + ust + "".join(govde) + alt + "</elements>\n"
           + '<styles><style name="default" family="Dialog" size="12" />'
             '<style name="hvl-default" family="Times New Roman" size="12" />'
             '<style name="imza" family="Arial" size="11" italic="true" /></styles>\n</template>')
    with zipfile.ZipFile(yol, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.xml", xml.encode("utf-8"))
        z.writestr("sign.sgn", b"imza")
    return yol


print("1) UDF okuma")
udf = ornek_udf(klasor / "Tutanak örneği.udf")
d = official.read_udf(udf)
metin = d.text()
kontrol(len(d.header) == 1 and len(d.footer) == 1, "üst ve alt bilgi okundu")
kontrol(sum(isinstance(b, official.Table) for b in d.body) == 1, "tablo okundu")
kontrol("DURUŞMA TUTANAĞI 😀" in metin and "öğrenci, çiçek, ığdır, şüphe, İSTANBUL & <ANKARA>." in metin,
        "Türkçe ve özel karakterler doğru (konumlar kaymadı)")
kontrol("Av. Örnek Kişi söz aldı:" in metin, "parçalar doğru birleşti", metin[:300])
p3 = d.body[2]
kontrol(p3.align == 3 and abs(p3.first - 36) < 0.01 and abs(p3.after - 6) < 0.01 and abs(p3.spacing - 0.5) < 0.01,
        "paragraf biçimi (iki yana yaslı, girinti, aralık)")
kontrol(p3.runs[1].bold and p3.runs[1].underline and p3.runs[2].italic and p3.runs[3].color == "#FF0000",
        "kalın, altı çizili, italik, renk")
kontrol(d.body[3].text().startswith("1. Birinci") and d.body[4].text().startswith("2. İkinci"), "numaralı liste")
kontrol(d.body[5].text().startswith("•"), "madde imi")
tb = next(b for b in d.body if isinstance(b, official.Table))
kontrol(len(tb.rows) == 2 and tb.rows[1][1][0].text() == "Keşif gideri ödendi" and tb.widths == [100.0, 300.0],
        "tablo hücreleri ve sütun genişlikleri")
kontrol(any(r.image for b in d.body if isinstance(b, official.Para) for r in b.runs), "resim okundu")
son = d.body[-1]
kontrol(son.runs[0].family == "Arial" and son.runs[0].italic and son.runs[0].size == 11, "stil tanımından biçim alındı",
        f"{son.runs[0].family} {son.runs[0].size} {son.runs[0].italic}")
kontrol(abs(d.margins[0] - 70.87) < 0.01 and abs(d.margins[2] - 56.69) < 0.01 and d.signed, "kenar boşlukları ve imza bilgisi")

print("2) UDF → düz metin, Word, PDF")
s, g = calistir("udf_convert", udf, klasor / "udf_txt", format="txt")
txt = s.outputs[0].read_text(encoding="utf-8-sig") if s.outputs else ""
kontrol(not s.errors and "ESAS NO\t: 2026/123 Esas" in txt and "Sıra\tAçıklama" in txt, "düz metin çıktısı", str(s.errors))
kontrol(any("imza" in x.lower() for x in g), "imzanın doğrulanmadığı günlükte yazıyor")
s, g = calistir("udf_convert", udf, klasor / "udf_docx", format="docx")
kontrol(not s.errors and len(s.outputs) == 1 and s.outputs[0].suffix == ".docx", "Word çıktısı üretildi", str(s.errors))
if s.outputs:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    w = Document(str(s.outputs[0]))
    ps = w.paragraphs
    kontrol(ps[0].text == "DURUŞMA TUTANAĞI 😀" and ps[0].alignment == WD_ALIGN_PARAGRAPH.CENTER
            and ps[0].runs[0].bold and ps[0].runs[0].font.size.pt == 14, "Word: başlık ortalı, kalın, 14 pt")
    kontrol(ps[2].alignment == WD_ALIGN_PARAGRAPH.JUSTIFY and abs(ps[2].paragraph_format.first_line_indent.pt - 36) < 0.1,
            "Word: iki yana yaslı ve girintili paragraf")
    kisi = [r for r in ps[2].runs if r.text == "Av. Örnek Kişi"]
    kontrol(bool(kisi) and kisi[0].bold and kisi[0].underline and kisi[0].font.name == "Times New Roman",
            "Word: kalın + altı çizili parça")
    kontrol(len(w.tables) == 1 and w.tables[0].cell(1, 1).text == "Keşif gideri ödendi", "Word: tablo")
    kontrol(len(w.inline_shapes) == 1, "Word: resim")
    kontrol("ÖRNEK ASLİYE" in w.sections[0].header.paragraphs[0].text
            and "Sayfa altı" in w.sections[0].footer.paragraphs[0].text, "Word: üst ve alt bilgi")
    kontrol(abs(w.sections[0].left_margin.pt - 70.87) < 0.1 and abs(w.sections[0].page_width.pt - 595.28) < 0.5,
            "Word: sayfa boyutu ve kenar boşluğu")
s, g = calistir("udf_convert", udf, klasor / "udf_pdf_dahili", format="pdf", engine="builtin")
kontrol(not s.errors and len(s.outputs) == 1, "PDF (dahili) üretildi", str(s.errors))
if s.outputs:
    pdf = fitz.open(str(s.outputs[0]))
    t = pdf[0].get_text()
    kontrol("DURUŞMA TUTANAĞI" in t and "öğrenci, çiçek, ığdır, şüphe, İSTANBUL & <ANKARA>." in t.replace("\n", " "),
            "PDF (dahili): yazı ve Türkçe karakterler", repr(t[:200]))
    kontrol("Keşif gideri ödendi" in t and "1. Birinci madde" in t, "PDF (dahili): tablo ve liste", repr(t[-300:]))
    kontrol(abs(pdf[0].rect.width - 595.28) < 0.5 and len(pdf[0].get_images()) == 1, "PDF (dahili): A4 ve resim")
    kalin = [sp for b in pdf[0].get_text("dict")["blocks"] if b["type"] == 0 for ln in b["lines"] for sp in ln["spans"]
             if "Örnek" in sp["text"]]
    kontrol(bool(kalin) and bool(kalin[0]["flags"] & 16), "PDF (dahili): kalın yazı kalın", str(kalin[:1]))
    pdf[0].get_pixmap(dpi=90).save(str(klasor / "udf_dahili.png"))
    pdf.close()
if office.is_installed("word"):
    s, g = calistir("udf_convert", udf, klasor / "udf_pdf_word", format="both", engine="word")
    kontrol(not s.errors and sorted(o.suffix for o in s.outputs) == [".docx", ".pdf"], "PDF + Word (Word ile) üretildi",
            str(s.errors))
    yol = next((o for o in s.outputs if o.suffix == ".pdf"), None)
    if yol:
        pdf = fitz.open(str(yol))
        t = pdf[0].get_text()
        kontrol("DURUŞMA TUTANAĞI" in t and "Keşif gideri ödendi" in t and "ÖRNEK ASLİYE" in t,
                "PDF (Word): yazı, tablo, üst bilgi")
        pdf[0].get_pixmap(dpi=90).save(str(klasor / "udf_word.png"))
        pdf.close()
else:
    print("  (Word kurulu değil: Word ile PDF denemesi atlandı)")

print("3) UDF hata durumları")
bozuk = klasor / "bozuk.udf"
bozuk.write_bytes(b"bu bir zip degil")
s, g = calistir("udf_convert", bozuk, klasor / "udf_hata")
kontrol(len(s.errors) == 1 and "geçerli bir UDF değil" in s.errors[0][1], "ZIP olmayan dosya anlaşılır hata verdi",
        str(s.errors))
bos = klasor / "icerik_yok.udf"
with zipfile.ZipFile(bos, "w") as z:
    z.writestr("baska.xml", "<a/>")
s, g = calistir("udf_convert", bos, klasor / "udf_hata")
kontrol(len(s.errors) == 1 and "content.xml" in s.errors[0][1], "content.xml yoksa anlaşılır hata")
duz = klasor / "yalniz_metin.udf"
with zipfile.ZipFile(duz, "w") as z:
    z.writestr("content.xml", '<template><content><![CDATA[Birinci satır\nİkinci satır\n]]></content></template>')
dd = official.read_udf(duz)
kontrol(dd.plain and dd.body[0].text() == "Birinci satır" and dd.body[1].text() == "İkinci satır",
        "biçim bilgisi yoksa düz metne düşüyor")
tanimsiz = klasor / "tanimsiz.udf"
with zipfile.ZipFile(tanimsiz, "w") as z:
    z.writestr("content.xml", '<template><content><![CDATA[Deneme yazısı\n]]></content><elements>'
                              '<paragraph Alignment="9" LeftIndent="abc"><bilinmeyen startOffset="0" length="13" '
                              'size="x" foreground="q"/><content startOffset="900" length="5"/></paragraph>'
                              '<garip/></elements></template>')
try:
    dt = official.read_udf(tanimsiz)
    kontrol(dt.body[0].text() == "Deneme yazısı" and dt.body[0].align == 0, "bozuk/bilinmeyen öznitelikler hataya yol açmadı")
except Exception as e:  # noqa: BLE001
    kontrol(False, "bozuk/bilinmeyen öznitelikler hataya yol açmadı", repr(e))


# ---------------------------------------------------------------- örnek EYP üret
SAHTE_TCKN = "12345678901"


def kucuk_pdf(yazi: str, sayfa: int = 1) -> bytes:
    dd_ = fitz.open()
    for i in range(sayfa):
        dd_.new_page().insert_text((72, 100), f"{yazi} {i + 1}", fontsize=14)
    return dd_.tobytes()


def ornek_eyp(yol: Path) -> Path:
    ns = "urn:dpt:eyazisma:schema:xsd:Ustveri-2"
    tip = "urn:dpt:eyazisma:schema:xsd:Tipler-2"
    ust = f"""<?xml version="1.0" encoding="UTF-8"?>
<Ustveri xmlns="{ns}" xmlns:t="{tip}">
 <BelgeId>11111111-2222-3333-4444-555555555555</BelgeId>
 <Konu>{escape("Hizmet İçi Eğitim & Toplantı Çağrısı")}</Konu>
 <GuvenlikKodu>TSD</GuvenlikKodu>
 <DagitimListesi>
  <Dagitim><t:KurumKurulus><t:KKK>111</t:KKK><t:Adi>Örnek İlçe Sağlık Müdürlüğü</t:Adi></t:KurumKurulus>
   <Ivedilik>IVD</Ivedilik><DagitimTuru>GRG</DagitimTuru></Dagitim>
  <Dagitim><t:GercekSahis><t:Kisi><t:IlkAdi>Deniz</t:IlkAdi><t:Soyadi>Örnek</t:Soyadi></t:Kisi>
   <t:TCKN>{SAHTE_TCKN}</t:TCKN><t:Gorev>Uzman</t:Gorev></t:GercekSahis>
   <Ivedilik>NRM</Ivedilik><DagitimTuru>BLG</DagitimTuru></Dagitim>
 </DagitimListesi>
 <Ekler>
  <Ek><t:Tur>DED</t:Tur><t:DosyaAdi>Liste.pdf</t:DosyaAdi><t:MimeTuru>application/pdf</t:MimeTuru>
   <t:Ad>Katılımcı Listesi</t:Ad><t:SiraNo>1</t:SiraNo><t:OzId>abc123</t:OzId></Ek>
  <Ek><t:Tur>DED</t:Tur><t:DosyaAdi>Tablo.xlsx</t:DosyaAdi><t:Ad>Bütçe Tablosu</t:Ad><t:SiraNo>2</t:SiraNo>
   <t:OzId>def456</t:OzId></Ek>
  <Ek><t:Tur>FZK</t:Tur><t:Ad>CD (1 adet)</t:Ad><t:SiraNo>3</t:SiraNo></Ek>
 </Ekler>
 <Ilgiler><Ilgi><t:Etiket>a</t:Etiket><t:BelgeNo>E-999</t:BelgeNo><t:Tarih>2026-11-02</t:Tarih>
  <t:Ad>Bakanlık yazısı</t:Ad></Ilgi></Ilgiler>
 <Dil>tur</Dil>
 <Olusturan><t:KurumKurulus><t:KKK>222</t:KKK><t:Adi>Örnek Devlet Hastanesi</t:Adi></t:KurumKurulus></Olusturan>
 <IlgiliListesi><Ilgili><t:GercekSahis><t:Kisi><t:IlkAdi>Gizli</t:IlkAdi><t:Soyadi>Kişi</t:Soyadi></t:Kisi>
  <t:TCKN>{SAHTE_TCKN}</t:TCKN></t:GercekSahis></Ilgili></IlgiliListesi>
 <DosyaAdi>Ust_Yazi.pdf</DosyaAdi>
 <SdpBilgisi><AnaSdp><t:Kod>774.01</t:Kod><t:Ad>Eğitim İşleri</t:Ad></AnaSdp></SdpBilgisi>
 <DogrulamaBilgisi><DogrulamaAdresi>https://dogrulama.ornek.gov.tr</DogrulamaAdresi></DogrulamaBilgisi>
</Ustveri>"""
    nihai = f"""<?xml version="1.0" encoding="UTF-8"?>
<NihaiUstveri xmlns="urn:dpt:eyazisma:schema:xsd:NihaiUstveri-2" xmlns:t="{tip}">
 <Tarih>2026-12-23T14:30:00+03:00</Tarih><BelgeNo>E-12345678-774.01-987654</BelgeNo>
 <BelgeImzalar><Imza><Imzalayan><t:Kisi><t:IlkAdi>Ayşe</t:IlkAdi><t:Soyadi>Örnek</t:Soyadi><t:Unvan>Uzm. Dr.</t:Unvan>
  </t:Kisi><t:TCKN>{SAHTE_TCKN}</t:TCKN></Imzalayan><Makam>Başhekim</Makam><Amac>İmza</Amac>
  <Tarih>2026-12-23T14:29:00+03:00</Tarih></Imza></BelgeImzalar>
</NihaiUstveri>"""
    with zipfile.ZipFile(yol, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", "<Types/>")
        z.writestr("UstYazi/Ust_Yazi.pdf", kucuk_pdf("Ust yazi sayfa"))
        z.writestr("Ekler/abc123_Liste.pdf", kucuk_pdf("Ek liste sayfa", 2))
        z.writestr("Ekler/def456_Tablo.xlsx", b"PK-sahte-excel")
        z.writestr("Ekler/../../kotu.txt", b"disari cikmamali")
        z.writestr("Ustveri/Ustveri.xml", ust.encode("utf-8"))
        z.writestr("NihaiUstveri/NihaiUstveri.xml", nihai.encode("utf-8"))
        z.writestr("Imzalar/ImzaCades.imz", b"imza")
    return yol


print("4) EYP: klasöre çıkarma")
eyp = ornek_eyp(klasor / "Ornek Paket.eyp")
s, g = calistir("eyp_open", eyp, klasor / "eyp_klasor")
adlar = sorted(o.name for o in s.outputs)
kontrol(not s.errors and "Üst Yazı.pdf" in adlar and "Ek 1 - Katılımcı Listesi.pdf" in adlar
        and "Ek 2 - Bütçe Tablosu.xlsx" in adlar and "Paket Bilgisi.pdf" in adlar, "üst yazı, ekler ve bilgi sayfası çıktı",
        f"{adlar} {s.errors}")
kontrol(all(o.parent.name == "Ornek Paket" and o.parent.parent == klasor / "eyp_klasor" for o in s.outputs),
        "bütün dosyalar tek klasörün içinde (paket içi yol kullanılmadı)", str([str(o) for o in s.outputs][:2]))
kontrol(not (klasor / "kotu.txt").exists() and not (klasor.parent / "kotu.txt").exists()
        and any("kotu" in a for a in adlar), "klasör dışına dosya yazılmadı")
kontrol(any("Ek 3" in x and "pakette yok" in x for x in g), "pakette olmayan fiziksel ek günlükte bildirildi", str(g))
bilgi = next((o for o in s.outputs if o.name == "Paket Bilgisi.pdf"), None)
if bilgi:
    b = fitz.open(str(bilgi))
    bt = " ".join(b[0].get_text().split())
    kontrol("Hizmet İçi Eğitim & Toplantı Çağrısı" in bt and "E-12345678-774.01-987654" in bt and "23.12.2026 14:30" in bt,
            "bilgi sayfası: konu, sayı, tarih", bt[:300])
    kontrol("Örnek Devlet Hastanesi" in bt and "Örnek İlçe Sağlık Müdürlüğü" in bt and "Gereği" in bt and "İvedi" in bt
            and "Deniz Örnek (Uzman)" in bt, "bilgi sayfası: gönderen ve dağıtım")
    kontrol("Katılımcı Listesi" in bt and "CD (1 adet)" in bt and "Fiziksel" in bt, "bilgi sayfası: ekler")
    kontrol("Uzm. Dr. Ayşe Örnek" in bt and "Başhekim" in bt, "bilgi sayfası: imzalayan")
    kontrol("774.01 Eğitim İşleri" in bt and "dogrulama.ornek.gov.tr" in bt and "02.11.2026" in bt,
            "bilgi sayfası: dosya planı, doğrulama adresi, ilgi")
    kontrol(SAHTE_TCKN not in bt and not re.search(r"\b\d{11}\b", bt), "bilgi sayfasında T.C. kimlik no YOK")
    kontrol("Gizli Kişi" not in bt, "ilgili kişi listesi bilgi sayfasına alınmadı")
    kontrol("doğrulanmamıştır" in bt, "imzanın doğrulanmadığı açıkça yazıyor")
    b[0].get_pixmap(dpi=90).save(str(klasor / "eyp_bilgi.png"))
    b.close()

print("5) EYP: tek PDF ve yalnızca üst yazı")
s, g = calistir("eyp_open", eyp, klasor / "eyp_tek", mode="merged", name_by_number=True)
pdfler = [o for o in s.outputs if o.suffix == ".pdf"]
kontrol(not s.errors and len(pdfler) == 1 and pdfler[0].name == "E-12345678-774.01-987654.pdf",
        "tek PDF, adı belge sayısı", f"{[o.name for o in s.outputs]} {s.errors}")
if pdfler:
    m = fitz.open(str(pdfler[0]))
    kontrol(m.page_count == 4, "üst yazı (1) + ek (2) + bilgi (1) = 4 sayfa", str(m.page_count))
    ic = [x[1] for x in m.get_toc()]
    kontrol(ic == ["Üst Yazı", "Ek 1 - Katılımcı Listesi", "Paket Bilgisi"], "yer imleri (içindekiler)", str(ic))
    m.close()
kontrol(any(o.suffix == ".xlsx" for o in s.outputs) and any("ayrı kaydedildi" in x for x in g),
        "PDF olmayan ek ayrı dosya olarak kaydedildi")
s, g = calistir("eyp_open", eyp, klasor / "eyp_ust", mode="letter")
kontrol(not s.errors and [o.name for o in s.outputs] == ["Ornek Paket.pdf"], "yalnızca üst yazı", str(s.outputs))
s, g = calistir("eyp_open", bozuk.with_suffix(".udf"), klasor / "eyp_hata")
kontrol(len(s.errors) == 1 and "e-Yazışma Paketi değil" in s.errors[0][1], "bozuk paket anlaşılır hata verdi")
kontrol(eyp.stat().st_size > 0 and zipfile.is_zipfile(eyp), "kaynak paket değişmedi")

if gercek and gercek.exists():
    print("6) Gerçek EYP paketi (yalnızca okunur; içerik ekrana yazılmaz)")
    boyut = gercek.stat().st_size
    with zipfile.ZipFile(gercek) as z:
        gi = official.read_eyp(z)
    kontrol(bool(gi.subject) and bool(gi.number) and bool(gi.date), "konu, sayı, tarih okundu")
    kontrol(len(gi.letter) >= 1, "üst yazı bulundu")
    kontrol(all(a["entry"] for a in gi.attachments if a["kind"] == "Paketin içinde"),
            "paket içi eklerin hepsi dosyasıyla eşleşti", f"{sum(1 for a in gi.attachments if a['entry'])}/{len(gi.attachments)}")
    kontrol(not gi.extra, "eşleşmeyen ek dosyası kalmadı", str(len(gi.extra)))
    kontrol(bool(gi.creator) and len(gi.recipients) >= 1, "gönderen ve dağıtım okundu")
    kontrol(len(gi.signers) >= 1, "imzalayan okundu")
    s, g = calistir("eyp_open", gercek, klasor / "eyp_gercek")
    kontrol(not s.errors and len(s.outputs) == len(gi.letter) + sum(1 for a in gi.attachments if a["entry"]) + 1,
            "klasöre çıkarma: beklenen sayıda dosya", f"{len(s.outputs)} {s.errors}")
    bilgi = next((o for o in s.outputs if o.name == "Paket Bilgisi.pdf"), None)
    if bilgi:
        b = fitz.open(str(bilgi))
        bt = " ".join(pg.get_text() for pg in b)
        kontrol(not re.search(r"\b\d{11}\b", bt), "gerçek paketin bilgi sayfasında T.C. kimlik no YOK")
        kontrol(len(bt) > 200, "bilgi sayfası dolu")
        b.close()
    s, g = calistir("eyp_open", gercek, klasor / "eyp_gercek_tek", mode="merged")
    pdfler = [o for o in s.outputs if o.suffix == ".pdf"]
    kontrol(not s.errors and len(pdfler) == 1 and fitz.open(str(pdfler[0])).page_count >= 2, "tek PDF üretildi",
            str(s.errors))
    kontrol(gercek.stat().st_size == boyut, "gerçek paket değişmedi")
    print(f"     (ek sayısı: {len(gi.attachments)}, dağıtım: {len(gi.recipients)}, imzalayan: {len(gi.signers)})")

sys.exit(bitir("Resmî yazışma"))
