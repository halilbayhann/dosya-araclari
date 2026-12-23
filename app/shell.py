"""49: Windows sağ tık menüsü, masaüstü kısayolu ve uygulama simgesi.

Kayıt defterinde yalnızca HKCU (geçerli kullanıcı) altına yazılır; yönetici izni gerekmez ve
'Kaldır' ile tamamen silinir.
"""
from __future__ import annotations

import ctypes
import sys
import winreg
from pathlib import Path

from PIL import Image, ImageDraw

from .paths import app_dir, data_dir

KEY_NAME = "DosyaAraclari"
# Paketlenmiş (exe) Dosya Araçları tek dosyadır: PDF Sayfa Düzenleyici aynı exe'nin bu kipiyle açılır.
STUDIO_FLAG = "--studio"
BASE = r"Software\Classes\SystemFileAssociations"

PDF_MENU = [("merge", "PDF'leri birleştir"), ("compress_pdf", "PDF'i sıkıştır"), ("split", "PDF'i böl"),
            ("organize", "Sayfaları düzenle"), ("pdf_editor", "PDF'i düzenle"), ("sign", "İmzala"),
            ("pdf_to_word", "Word'e dönüştür"), ("pdf_to_images", "Resme dönüştür"), ("encrypt", "Şifrele")]
IMAGE_MENU = [("images_to_pdf", "PDF'ye dönüştür"), ("resize_image", "Boyutlandır"), ("compress_image", "Sıkıştır"),
              ("image_convert", "Biçimini dönüştür"), ("strip_metadata", "Konum bilgisini sil")]
MENUS = {
    ".pdf": PDF_MENU,
    **{e: IMAGE_MENU for e in (".jpg", ".jpeg", ".png", ".heic", ".webp", ".bmp", ".tif", ".tiff", ".gif")},
    **{e: [("word_to_pdf", "PDF'ye dönüştür"), ("compress_office", "Sıkıştır")] for e in (".doc", ".docx", ".rtf", ".odt")},
    **{e: [("excel_to_pdf", "PDF'ye dönüştür"), ("compress_office", "Sıkıştır")] for e in (".xls", ".xlsx", ".csv")},
    **{e: [("ppt_to_pdf", "PDF'ye dönüştür"), ("compress_ppt", "Sıkıştır")] for e in (".ppt", ".pptx")},
}


def icon_path() -> Path:
    p = data_dir() / "uygulama.ico"
    if not p.exists():
        make_icon(p)
    return p


def make_icon(dst: Path):
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(S):  # turuncu-kırmızı geçişli zemin
        t = y / S
        col = (int(229 + (240 - 229) * t), int(83 + (138 - 83) * t), int(61 + (75 - 61) * t), 255)
        d.line([(0, y), (S, y)], fill=col)
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), 56, fill=255)
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    d.polygon([(70, 44), (160, 44), (196, 80), (196, 212), (70, 212)], fill=(255, 255, 255, 255))
    d.polygon([(160, 44), (160, 80), (196, 80)], fill=(255, 214, 200, 255))
    for i, w in enumerate((96, 80, 96, 60)):
        d.rounded_rectangle((92, 104 + i * 24, 92 + w, 114 + i * 24), 5, fill=(229, 83, 61, 255))
    img.save(dst, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def studio_icon_path() -> Path:
    p = data_dir() / "sayfa_duzenleyici.ico"
    if not p.exists():
        make_studio_icon(p)
    return p


def make_studio_icon(dst: Path):
    """Mavi zemin üzerinde üst üste sayfalar ve sıralama oku."""
    S = 256
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for y in range(S):
        t = y / S
        d.line([(0, y), (S, y)], fill=(int(43 + 40 * t), int(125 + 35 * t), int(233 + 12 * t), 255))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, S - 1, S - 1), 56, fill=255)
    img.putalpha(mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((40, 60, 128, 180), 10, fill=(255, 255, 255, 170))
    d.rounded_rectangle((70, 46, 158, 166), 10, fill=(255, 255, 255, 220))
    d.rounded_rectangle((100, 32, 188, 152), 10, fill=(255, 255, 255, 255))
    for i, w in enumerate((60, 48, 60)):
        d.rounded_rectangle((114, 58 + i * 22, 114 + w, 67 + i * 22), 4, fill=(43, 125, 233, 255))
    d.line([(70, 210), (190, 210)], fill=(255, 255, 255, 255), width=12)
    d.polygon([(190, 192), (220, 210), (190, 228)], fill=(255, 255, 255, 255))
    img.save(dst, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _python_base(script: str) -> str:
    if _frozen():
        return f'"{sys.executable}"' + (f" {STUDIO_FLAG}" if script == "sayfa_duzenleyici.py" else "")
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" "{app_dir() / script}"'


def launch_command(tool: str | None = None) -> str:
    if tool == "organize":  # sayfa düzenleme ayrı programda açılır
        return _python_base("sayfa_duzenleyici.py") + ' "%1"'
    return _python_base("main.py") + (f" --tool {tool}" if tool else "") + ' "%1"'


def launch_studio(files: list[str] | None = None):
    """PDF Sayfa Düzenleyici'yi ayrı bir program olarak başlatır (açıksa dosyalar ona eklenir)."""
    import subprocess
    exe = Path(sys.executable)
    if _frozen():
        subprocess.Popen([str(exe), STUDIO_FLAG, *[str(f) for f in (files or [])]], cwd=str(exe.parent))
        return
    pyw = exe.with_name("pythonw.exe")
    subprocess.Popen([str(pyw if pyw.exists() else exe), str(app_dir() / "sayfa_duzenleyici.py"),
                      *[str(f) for f in (files or [])]], cwd=str(app_dir()))


def _delete_tree(root, path: str):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                _delete_tree(root, path + "\\" + sub)
        winreg.DeleteKey(root, path)
    except FileNotFoundError:
        pass


def _notify_shell():
    try:
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass


def is_installed() -> bool:
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{BASE}\.pdf\shell\{KEY_NAME}"))
        return True
    except OSError:
        return False


def install():
    ico = str(icon_path())
    for ext, items in MENUS.items():
        root = rf"{BASE}\{ext}\shell\{KEY_NAME}"
        _delete_tree(winreg.HKEY_CURRENT_USER, root)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root) as k:
            winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, "Dosya Araçları")
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, ico)
            winreg.SetValueEx(k, "SubCommands", 0, winreg.REG_SZ, "")
        entries = items + [(None, "Dosya Araçları'nda aç…")]
        for i, (tool, text) in enumerate(entries):
            sub = rf"{root}\shell\{i:02d}_{tool or 'ac'}"
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub) as k:
                winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, text)
                if tool is None:
                    winreg.SetValueEx(k, "CommandFlags", 0, winreg.REG_DWORD, 0x20)  # üstüne ayırıcı çizgi
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, sub + r"\command") as k:
                winreg.SetValueEx(k, "", 0, winreg.REG_SZ, launch_command(tool))
    _notify_shell()


def uninstall():
    for ext in MENUS:
        _delete_tree(winreg.HKEY_CURRENT_USER, rf"{BASE}\{ext}\shell\{KEY_NAME}")
    _notify_shell()


def create_desktop_shortcut(studio: bool = False) -> Path:
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    desktop = Path(shell.SpecialFolders("Desktop"))
    lnk = desktop / ("PDF Sayfa Düzenleyici.lnk" if studio else "Dosya Araçları.lnk")
    sh = shell.CreateShortCut(str(lnk))
    if _frozen():
        sh.TargetPath = sys.executable
        if studio:
            sh.Arguments = STUDIO_FLAG
        sh.WorkingDirectory = str(Path(sys.executable).parent)
    else:
        exe = Path(sys.executable)
        pyw = exe.with_name("pythonw.exe")
        sh.TargetPath = str(pyw if pyw.exists() else exe)
        sh.Arguments = f'"{app_dir() / ("sayfa_duzenleyici.py" if studio else "main.py")}"'
        sh.WorkingDirectory = str(app_dir())
    sh.IconLocation = str(studio_icon_path() if studio else icon_path())
    sh.Description = "PDF birleştir, böl, sayfaları düzenle" if studio else "PDF, Office ve fotoğraf araçları"
    sh.Save()
    return lnk
