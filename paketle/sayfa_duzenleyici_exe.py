"""PDF Sayfa Düzenleyici'yi Windows exe'sine paketler (PyInstaller, klasör + zip).

Kullanım (proje klasöründe):  .venv\\Scripts\\python.exe paketle\\sayfa_duzenleyici_exe.py
Çıktı: dist\\PDF Sayfa Düzenleyici\\PDF Sayfa Düzenleyici.exe  ve  dist\\PDF_Sayfa_Duzenleyici_v<sürüm>.zip
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import VERSION  # noqa: E402
from app.shell import make_studio_icon  # noqa: E402
from app.studio import STUDIO_NAME  # noqa: E402

BUILD = ROOT / "build"
DIST = ROOT / "dist"

# Sayfa Düzenleyici'nin kullanmadığı, Dosya Araçları'na ait büyük kütüphaneler pakete alınmaz
EXCLUDE = ["numpy", "cv2", "pdf2docx", "fontTools", "docx", "pptx", "openpyxl", "pikepdf", "pdfplumber",
           "pdfminer", "pypdfium2", "pypdfium2_raw", "lxml", "win32com", "pythoncom", "pywintypes", "win32api",
           "tkinter", "xlsxwriter", "fire", "termcolor", "cryptography", "cffi", "unittest", "pydoc_data"]

VERSION_FILE = """VSVersionInfo(
  ffi=FixedFileInfo(filevers=({v}, 0), prodvers=({v}, 0), mask=0x3f, flags=0x0, OS=0x40004, fileType=0x1,
                    subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041F04B0', [
      StringStruct('CompanyName', 'Dosya Araçları'),
      StringStruct('FileDescription', '{name}'),
      StringStruct('FileVersion', '{ver}'),
      StringStruct('InternalName', '{name}'),
      StringStruct('OriginalFilename', '{name}.exe'),
      StringStruct('ProductName', '{name}'),
      StringStruct('ProductVersion', '{ver}')])]),
    VarFileInfo([VarStruct('Translation', [0x041F, 1200])])
  ]
)
"""


def main():
    BUILD.mkdir(exist_ok=True)
    icon = BUILD / "sayfa_duzenleyici.ico"
    make_studio_icon(icon)
    vfile = BUILD / "surum.txt"
    vt = ", ".join(VERSION.split("."))
    vfile.write_text(VERSION_FILE.format(v=vt, ver=VERSION, name=STUDIO_NAME), encoding="utf-8")
    target = DIST / STUDIO_NAME
    if target.exists():
        shutil.rmtree(target)

    import PyInstaller.__main__
    args = [
        str(ROOT / "sayfa_duzenleyici.py"),
        "--name", STUDIO_NAME,
        "--windowed", "--onedir", "--noconfirm", "--clean",
        "--icon", str(icon),
        "--version-file", str(vfile),
        "--paths", str(ROOT),
        "--distpath", str(DIST),
        "--workpath", str(BUILD / "pyinstaller"),
        "--specpath", str(BUILD),
        "--hidden-import", "pillow_heif",
    ]
    for mod in EXCLUDE:
        args += ["--exclude-module", mod]
    PyInstaller.__main__.run(args)

    # Kullanılmayan büyük Qt parçaları: yazılımsal OpenGL ve Türkçe dışındaki çeviriler
    qt = target / "_internal" / "PySide6"
    (qt / "opengl32sw.dll").unlink(missing_ok=True)
    for qm in (qt / "translations").glob("*.qm"):
        if not qm.stem.endswith("_tr"):
            qm.unlink()

    (target / "OKU BENİ.txt").write_text(
        f"{STUDIO_NAME} {VERSION}\n\n"
        f"Çalıştırmak için '{STUDIO_NAME}.exe' dosyasına çift tıklayın. Kurulum gerekmez; bu klasörü\n"
        "istediğiniz yere (ör. Belgeler) kopyalayıp exe'ye sağ tıklayarak masaüstüne kısayol gönderebilirsiniz.\n\n"
        "İlk açılışta Windows 'Bilgisayarınız korundu' uyarısı verirse: 'Ek bilgi' > 'Yine de çalıştır'.\n"
        "(Program dijital olarak imzalı olmadığı için bu uyarı normaldir.)\n\n"
        "_internal klasörünü silmeyin; exe onunla birlikte çalışır.\n"
        "Ayarlar ve son çalışma: %APPDATA%\\DosyaAraclari\n", encoding="utf-8-sig")
    zip_base = DIST / f"PDF_Sayfa_Duzenleyici_v{VERSION}"
    archive = shutil.make_archive(str(zip_base), "zip", root_dir=DIST, base_dir=STUDIO_NAME)
    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    print(f"\nTAMAM\nKlasör: {target}  ({size / 1024 / 1024:.0f} MB)\nZip:    {archive}  "
          f"({Path(archive).stat().st_size / 1024 / 1024:.0f} MB)")


if __name__ == "__main__":
    main()
