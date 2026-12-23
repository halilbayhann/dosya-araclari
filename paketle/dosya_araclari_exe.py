"""Dosya Araçları'nı (60 araç + PDF Sayfa Düzenleyici) Python gerektirmeyen Windows exe'sine paketler.

Kullanım (proje klasöründe):  .venv\\Scripts\\python.exe paketle\\dosya_araclari_exe.py
Çıktı: dist\\Dosya Araçları\\Dosya Araçları.exe  ve  dist\\Dosya_Araclari_v<sürüm>.zip

Derlemeden sonra exe kendini sınayabilir:
  "dist\\Dosya Araçları\\Dosya Araçları.exe" --selftest <boş klasör>     →  <klasör>\\selftest.json içinde "ok": true
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import APP_NAME, VERSION  # noqa: E402
from app.shell import make_icon  # noqa: E402
from sayfa_duzenleyici_exe import VERSION_FILE  # noqa: E402  (aynı klasördeki betik)

BUILD = ROOT / "build"
DIST = ROOT / "dist"

# Adıyla (import_module) yüklenen ekranlar ile işlev içinde yüklenen kipler: PyInstaller'a açıkça bildirilir
HIDDEN = ["app.ui.form_fill", "app.ui.workflows", "app.ui.scan_page", "app.ui.rename_page", "app.ui.bookmark_page",
          "app.ui.editor", "app.ui.settings_page", "app.selftest", "app.studio.main", "pillow_heif", "zxingcpp"]
EXCLUDE = ["tkinter", "pydoc_data"]


def main():
    BUILD.mkdir(exist_ok=True)
    icon = BUILD / "dosya_araclari.ico"
    make_icon(icon)
    vfile = BUILD / "surum_ana.txt"
    vfile.write_text(VERSION_FILE.format(v=", ".join(VERSION.split(".")), ver=VERSION, name=APP_NAME), encoding="utf-8")
    target = DIST / APP_NAME
    if target.exists():
        shutil.rmtree(target)

    import PyInstaller.__main__
    args = [
        str(ROOT / "main.py"),
        "--name", APP_NAME,
        "--windowed", "--onedir", "--noconfirm", "--clean",
        "--icon", str(icon),
        "--version-file", str(vfile),
        "--paths", str(ROOT),
        "--distpath", str(DIST),
        "--workpath", str(BUILD / "pyinstaller_ana"),
        "--specpath", str(BUILD),
        "--add-data", f"{ROOT / 'tessdata'};tessdata",  # OCR dil dosyaları (Türkçe + İngilizce)
    ]
    for mod in HIDDEN:
        args += ["--hidden-import", mod]
    for mod in EXCLUDE:
        args += ["--exclude-module", mod]
    PyInstaller.__main__.run(args)

    # Kullanılmayan büyük parçalar: yazılımsal OpenGL, Türkçe dışındaki Qt çevirileri, OpenCV'nin video eklentisi
    inner = target / "_internal"
    qt = inner / "PySide6"
    (qt / "opengl32sw.dll").unlink(missing_ok=True)
    for qm in (qt / "translations").glob("*.qm"):
        if not qm.stem.endswith("_tr"):
            qm.unlink()
    for dll in (inner / "cv2").glob("opencv_videoio_ffmpeg*.dll"):
        dll.unlink()

    (target / "OKU BENİ.txt").write_text(
        f"{APP_NAME} {VERSION}\n\n"
        f"Çalıştırmak için '{APP_NAME}.exe' dosyasına çift tıklayın. Kurulum ve Python gerekmez.\n"
        "Bu klasörü istediğiniz yere (ör. Belgeler) kopyalayın; masaüstü kısayolunu ve sağ tık menüsünü\n"
        "programın içinden, Ayarlar ekranından ekleyebilirsiniz. Klasörü sonradan taşırsanız ikisini de\n"
        "Ayarlar'dan yeniden ekleyin.\n\n"
        "PDF Sayfa Düzenleyici bu programın içindedir: ana ekrandaki 'PDF Sayfa Düzenleyici' aracıyla açılır.\n\n"
        "İlk açılışta Windows 'Bilgisayarınız korundu' uyarısı verirse: 'Ek bilgi' > 'Yine de çalıştır'.\n"
        "(Program dijital olarak imzalı olmadığı için bu uyarı normaldir.)\n\n"
        "Bazı araçlar bilgisayardaki başka programları kullanır:\n"
        "  - Word / Excel / PowerPoint dosyalarını PDF'e çevirmek için Microsoft Office kurulu olmalıdır.\n"
        "  - Web sayfasını (HTML) PDF'e çevirmek için Microsoft Edge ya da Google Chrome gerekir.\n"
        "  - Tarayıcıdan taramak için tarayıcının Windows sürücüsü kurulu olmalıdır.\n"
        "Diğer bütün araçlar (PDF, resim, OCR, QR, UDF/EYP…) internetsiz ve ek program olmadan çalışır.\n\n"
        "_internal klasörünü silmeyin; exe onunla birlikte çalışır.\n"
        "Ayarlar ve imzalar: %APPDATA%\\DosyaAraclari\n", encoding="utf-8-sig")
    zip_base = DIST / f"Dosya_Araclari_v{VERSION}"
    archive = shutil.make_archive(str(zip_base), "zip", root_dir=DIST, base_dir=APP_NAME)
    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    print(f"\nTAMAM\nKlasör: {target}  ({size / 1024 / 1024:.0f} MB)\nZip:    {archive}  "
          f"({Path(archive).stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
