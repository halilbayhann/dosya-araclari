"""Arayüzün pencere açmadan ekran görüntülerini alır (göz denetimi için).

Kullanım: .venv\\Scripts\\python.exe test\\ekran.py <çıktı_klasörü> [koyu]
"""
import sys
from pathlib import Path

from ortak import gecici, ornek_pdf, pompa, uygulama

cikti = Path(sys.argv[1]) if len(sys.argv) > 1 else gecici("da_ekran_")
cikti.mkdir(parents=True, exist_ok=True)
koyu = len(sys.argv) > 2 and sys.argv[2] == "koyu"
app = uygulama()

from app.core import TOOLS  # noqa: E402
from app.settings import settings  # noqa: E402
from app.ui import theme  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402

from app.ui import signature  # noqa: E402

signature.SignatureDialog.exec = lambda self: 0  # kipli pencere testte beklemesin

if koyu:
    theme.apply(app, "dark")
settings.set("pinned_tools", ["merge", "compress_pdf", "pdf_editor"])
settings.set("recent_tools", ["split", "ocr_pdf"])
ornek = ornek_pdf(gecici() / "ornek.pdf", 4)
ek = "_koyu" if koyu else ""

win = MainWindow()
win.resize(1360, 860)
win.show()
pompa()
win.grab().save(str(cikti / f"1_ana{ek}.png"))

win.home.search.setText("sıkıştır")
pompa()
win.grab().save(str(cikti / f"1b_arama{ek}.png"))
win.home.search.setText("")

win.open_tool("compress_pdf", [str(ornek)])
pompa()
page = win.tool_pages["compress_pdf"]
page.start()
for _ in range(200):
    pompa(5, 0.05)
    if page.worker is None:
        break
pompa()
win.grab().save(str(cikti / f"2_arac_sonuc{ek}.png"))

for tid in ("pdf_editor", "sign"):
    if tid in TOOLS:
        win.open_tool(tid, [str(ornek)])
        pompa(40, 0.4)
        win.grab().save(str(cikti / f"3_{tid}{ek}.png"))

for tid in sys.argv[3:]:
    if tid in TOOLS:
        win.open_tool(tid, [])
        pompa(40, 0.3)
        win.grab().save(str(cikti / f"4_{tid}{ek}.png"))

win._show_custom("settings")
pompa()
win.grab().save(str(cikti / f"5_ayarlar{ek}.png"))
win.open_tool("workflows", [])
pompa()
win.grab().save(str(cikti / f"6_akislar{ek}.png"))
for p in win.custom_pages.values():
    p.dirty = False
win.close()
print("ekran görüntüleri:", cikti)
