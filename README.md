# Dosya Araçları

PDF, Office ve fotoğraf işlemleri için Windows masaüstü programı. Tüm işlemler bilgisayarda yapılır; dosyalar
internete gönderilmez (yalnızca "Web Sayfası → PDF" aracı, verilen adresi açmak için internete bağlanır).

## İndirme

Kurulumsuz, Python gerektirmeyen hâli deponun **Releases** bölümündedir. İki ayrı indirme vardır:

| Dosya | İçinde ne var |
|---|---|
| `Dosya_Araclari_v<sürüm>.zip` | Programın tamamı: 60 araç **ve** PDF Sayfa Düzenleyici |
| `PDF_Sayfa_Duzenleyici_v<sürüm>.zip` | Yalnızca PDF Sayfa Düzenleyici (küçük indirme) |

Zip'i indirip bir klasöre açın ve içindeki exe'ye çift tıklayın. Masaüstü kısayolu ve sağ tık menüsü programın
**Ayarlar** ekranından eklenir. Word/Excel/PowerPoint dönüştürmeleri için Microsoft Office, web sayfası → PDF için
Edge ya da Chrome o bilgisayarda kurulu olmalıdır; diğer araçlar ek program istemez.

## Kaynaktan kurulum

Exe yerine kaynak koddan çalıştırmak için (Python 3.15 gerekir) proje klasöründe bir kez:

```
py -3.15 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Çalıştırma

`Dosya Araçları.bat` dosyasına çift tıklayın. Masaüstü kısayolu ve sağ tık menüsü **Ayarlar** ekranından
eklenebilir.

Komut satırından: `.venv\Scripts\pythonw.exe main.py [--tool ARAÇ_ID] [dosyalar...]`

## PDF Sayfa Düzenleyici (ayrı program)

`PDF Sayfa Düzenleyici.bat` ile açılır (Dosya Araçları'ndaki "PDF Sayfa Düzenleyici" kartı ve sağ tık menüsündeki
"Sayfaları düzenle" de bunu açar). Birleştir, böl, sayfa ekle/çıkar/sil, döndür ve çok sayfa tek kâğıda aynı ekranda:

- Her eklenen PDF (ya da resim) bir **satır** olur; her satır kaydedilince ayrı bir PDF'dir.
- Sayfaları satır içinde ya da satırlar arasında sürükleyin; **Ctrl** basılı bırakırsanız kopyalanır.
  Dosya Gezgini'nden bir satırın istediğiniz yerine dosya bırakabilirsiniz.
- Sürüklemeden sıralama: sayfayı seçip **Öne al / Arkaya al** (Ctrl+← / Ctrl+→); sağ tık → Taşı →
  en başa / en sona / şu sıraya.
- Her satırdaki **Böl…**: her sayfa ayrı PDF, her N sayfada bir (2/3/5/10 hazır), aralıklara göre,
  seçtiğiniz sayfalardan, eşit parçalara. "Böl ve kaydet" parçaları `<ad>_parcalar` klasörüne yazar
  (`rapor_sayfa-01-05.pdf` …); "Yalnızca ekranda böl" parçaları satır yapar.
- Satır menüsü (üç nokta): çıktıyı önizle, aşağıdakiyle birleştir, ters çevir, önlü-arkalı sırala, kopyasını oluştur.
  "Kâğıt başına" ile 2/4/6/8/9/16 sayfa tek kâğıda.
- Seçili sayfalar: döndür, çoğalt, boş sayfa, buradan böl, yeni belgeye taşı/kopyala, kes/kopyala/yapıştır, sil.
- **Seç**: tek/çift sayfalar, aralık (`1-5, 8, 10-son`), boş sayfalar, yatay/dikey, belirli dosyadan gelenler,
  seçimi tersine çevir (etkin belgede).
- **Ayarlar** (kaydetme ayarları): sıkıştırma, tüm sayfaları A4'e sığdırma, sayfa numarası, kaynak dosya
  adlarıyla yer imi, açılış şifresi. Kaydet / Tümünü kaydet / Böl ve kaydet / Yazdır için geçerli.
- **Yazdır** (Ctrl+P), **Son** kullanılan dosyalar, **Nasıl kullanılır?** (F1) — örnekli kılavuz ve kısayollar.
- Ctrl+Z / Ctrl+Y geri al/yinele, çift tık büyük önizleme, son çalışma ve pencere konumu hatırlanır.
- Kaynak dosyalar hiç değiştirilmez.

## Exe olarak paketleme

```
.venv\Scripts\python.exe -m pip install pyinstaller      (yalnızca ilk kez)
.venv\Scripts\python.exe paketle\dosya_araclari_exe.py       (programın tamamı)
.venv\Scripts\python.exe paketle\sayfa_duzenleyici_exe.py    (yalnızca PDF Sayfa Düzenleyici)
```

Çıktı: `dist\Dosya Araçları\` ve `dist\PDF Sayfa Düzenleyici\` (exe + `_internal`) ile aynı klasörlerin zip'leri.
Python gerektirmez; başka bilgisayara zip'i kopyalayıp açmak yeterlidir. OCR dil dosyaları (`tessdata`) pakete
dahildir. Tam pakette PDF Sayfa Düzenleyici ayrı bir exe değil, aynı exe'nin `--studio` kipidir.

Not: OCR motoru (Tesseract) dil dosyalarını Türkçe harfli bir klasör yolundan (ör. `Dosya Araçları\_internal\tessdata`)
kendi başına açamaz. `app/ops/ocr.py` içindeki `tess_dir` bunu çözer: önce Windows'un kısa (8.3) yolunu, o yoksa
klasörün içine geçip göreli yolu kullanır. Kendini sınama komutu iki yolu da dener.

Derlenen exe pencere göstermeden kendini sınayabilir (`selftest.json` içinde `"ok": true` olmalı):

- `"Dosya Araçları.exe" --selftest <boş klasör>` — örnek dosyalar üretir, 30'dan fazla aracı birer kez çalıştırır
  (PDF → Word/Excel/PowerPoint, OCR, şifreleme, PDF/A, QR, UDF; Office ve Edge varsa onlar da), bütün araç
  ekranlarını kurar. Gerçek ayarlara dokunmaz; ayar klasörü verilen klasörün içine yönlendirilir.
- `"Dosya Araçları.exe" --studio --selftest <klasör> <dosyalar…>` ya da
  `"PDF Sayfa Düzenleyici.exe" --selftest <klasör> <dosyalar…>` — dosyaları yükleyip kaydeder, pencereyi kurar
  ve ikonların çizildiğini denetler.

## Araçlar (60)

| Grup | Araçlar |
|---|---|
| PDF'ye dönüştür | Word, Excel, PowerPoint, Resim, Metin (TXT), Web sayfası / HTML, **Tarayıcıdan PDF'e** |
| PDF'den dönüştür | Word, Excel (tablo algılama), PowerPoint, Resim, Metin, gömülü resimleri çıkarma |
| Diğer dönüşümler | Resim biçimleri (JPG/PNG/WEBP/HEIC/AVIF/BMP/TIFF/GIF/ICO), Office biçimleri (doc⇄docx, xls⇄xlsx, ppt⇄pptx, ODF), OCR: aranabilir PDF, OCR: resimden yazıya |
| Sayfa işlemleri | Birleştir, Böl (aralık / her N sayfa / boyut / yer imi), Sayfa sil, Sayfa çıkar, Görsel sayfa düzenleyici, Döndür, Sayfa ekle, Kırp, Çoklu sayfa tek kâğıda, Boş sayfaları sil |
| PDF düzenleme | Sayfa numarası, Filigran, Üst/alt bilgi, PDF Düzenle, İmzala, Karartma, Form doldur + düzleştir, Belge bilgileri, **Yer imi (içindekiler) düzenle** |
| Güvenlik ve bakım | Şifrele (AES-256 + izinler), Şifre kaldır, Bozuk PDF onar, İki PDF'i karşılaştır, **PDF/A'ya dönüştür (arşiv)** |
| Sıkıştırma | PDF (seviye / hedef MB), PowerPoint, Word ve Excel, Resim (seviye / hedef KB), PDF'i siyah-beyaz yap |
| Fotoğraf | Boyutlandır (yüzde / piksel / hazır ölçüler), Kırp, Döndür / aynala, Filigran / yazı, Konum ve EXIF sil |
| Resmî yazışma | **UYAP belgesi (UDF) → PDF / Word / metin**, **e-Yazışma Paketi (EYP) aç** (üst yazı, ekler, paket bilgisi sayfası) |
| Pratik araçlar | **QR kod oluştur** (bağlantı, yazı, Wi-Fi, kartvizit, e-posta, telefon), **Barkod oluştur** (Code 128, EAN-13, Code 39, ITF, Data Matrix, PDF417), **QR kod / barkod oku**, **Toplu yeniden adlandır** |
| Program | Sağ tık menüsü, İş akışları (birden çok adımı tek tıkla çalıştırma) |

Ana ekranda sık kullandığınız araçları yıldızla **sabitleyebilirsiniz**; Ctrl+K ile araç aranır. İş bitince
önceki / sonraki dosya boyutu özeti gösterilir.

### PDF Düzenle

- Sayfaya doğrudan yazı yazma (yazı tipi, boyut, renk, kalın/italik, hizalama); **var olan yazıyı değiştirme ve silme**
  (satıra çift tık).
- Şekiller (dikdörtgen, elips, çizgi, ok, serbest çizim): çizgi ve **dolgu rengi, saydamlık**, köşelerden boyutlandırma.
- Yazıyı seçerek **vurgulama, altını çizme, üstünü çizme**; yapışkan not; beyazlatma ve kalıcı karartma.
- **Hazır damgalar** (ASLI GİBİDİR, TASLAK, ONAYLANDI, tarih…), resim ve kayıtlı imza ekleme.
- **Sayfa küçük resimleri**, **belgede bul** (Ctrl+F), yakınlaştırma.
- **Geri al / yinele** (Ctrl+Z / Ctrl+Y), kopyala-yapıştır (Ctrl+C / Ctrl+V), çoğalt, tüm sayfalara kopyala, öne/arkaya al.
- Kaydedilen PDF ekrandakiyle aynıdır; kaynak dosya değişmez.

### Yeni araçlar hakkında

- **Tarayıcıdan PDF'e:** Windows'un tarayıcı altyapısını (WIA) kullanır; sürücüsü kurulu tarayıcılar listelenir.
  Camdan ya da belge besleyiciden tarar, sayfalar sıralanıp döndürülür, tek PDF kaydedilir; tarayıcı yoksa resim/PDF
  dosyalarından da sayfa eklenebilir. Kayıttan sonra tek tıkla OCR aracına geçilir.
- **UDF:** UYAP Editör gerekmez. Sayfa düzeni UYAP Editör'dekiyle birebir aynı olmayabilir; e-imza doğrulanmaz.
- **EYP:** Üst yazı ve ekler çıkarılır; konu, sayı, tarih, dağıtım ve imzalayan dökümü ayrı sayfa olarak eklenebilir.
  T.C. kimlik numaraları dökümde yer almaz. E-imza doğrulanmaz; şifreli paketler açılamaz.
- **PDF/A:** Dosyayı PDF/A-2b kurallarına göre düzenler (renk profili, kimlik bilgisi, betik ve eklerin kaldırılması,
  yazı tipi denetimi). Resmî bir doğrulayıcıyla (veraPDF) denetlenmemiştir.
- **Toplu yeniden adlandır:** Kalıp (`{ad}`, `{n}`, `{tarih}`, `{bugün}`, `{klasör}`), bul-değiştir, harf düzeni;
  sonuç önceden görülür, son işlem geri alınabilir.

## Gereksinimler

- Windows 10/11 (64 bit). Exe sürümü Python istemez; kaynaktan çalıştırmak için Python 3.15
  (paketler `.venv` içinde, liste: `requirements.txt`)
- Word/Excel/PowerPoint → PDF ve Office biçimi dönüştürme için Microsoft Office
- Web sayfası → PDF için Microsoft Edge (Windows'ta hazır gelir)
- OCR dil dosyaları `tessdata` klasöründe (Türkçe, İngilizce; Tesseract projesinin Apache-2.0 lisanslı dosyaları)
- Tarama için tarayıcının Windows sürücüsü (WIA); QR kod / barkod için `zxing-cpp` (`.venv` içinde kurulu)

## Testler

Testler pencere açmadan çalışır ve gerçek ayar klasörüne dokunmaz (ayarlar geçici bir klasöre yönlendirilir).

```
cd test
..\.venv\Scripts\python.exe -X utf8 duman.py        (bütün araçlar birer kez + bütün ekranlar; "tam" eklenirse Office/Edge araçları da)
..\.venv\Scripts\python.exe -X utf8 duzenleyici.py  (PDF Düzenle)
..\.venv\Scripts\python.exe -X utf8 resmi.py        (UDF ve EYP)
..\.venv\Scripts\python.exe -X utf8 pratik.py       (QR/barkod, PDF/A, adlandırma, yer imi)
..\.venv\Scripts\python.exe -X utf8 sayfalar.py     (adlandırma, yer imi ve tarama ekranları)
..\.venv\Scripts\python.exe -X utf8 studyo.py       (PDF Sayfa Düzenleyici)
..\.venv\Scripts\python.exe -X utf8 ekran.py <klasör> [koyu]   (göz denetimi için ekran görüntüleri)
```

Her betik sonunda "sonuç: X/Y geçti" yazar. Bir çıktı klasörü verilirse üretilen dosyalar ve ekran görüntüleri
oraya kaydedilir.

## Notlar

- Orijinal dosyaların üzerine hiçbir zaman yazılmaz; sonuçlar yeni adla kaydedilir (ör. `rapor_sikistirilmis.pdf`).
- Ayarlar, kayıtlı imzalar ve hata kaydı: `%APPDATA%\DosyaAraclari`
- Sağ tık menüsü yalnızca geçerli kullanıcı için (HKCU) eklenir ve Ayarlar'dan tek tıkla kaldırılır.
