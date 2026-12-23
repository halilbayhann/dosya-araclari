"""Tüm ikonları tek resimde gösterir (göz denetimi için).

Kullanım: .venv\\Scripts\\python.exe test\\ikon_sayfasi.py <çıktı.png>
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui import icons  # noqa: E402

app = QApplication(sys.argv[:1])
names = list(icons.ICONS)
cols, cell_w, cell_h = 10, 118, 92
rows = (len(names) + cols - 1) // cols
img = QImage(cols * cell_w, rows * cell_h, QImage.Format_ARGB32)
img.fill(QColor("#FFFFFF"))
p = QPainter(img)
f = QFont("Segoe UI")
f.setPixelSize(11)
p.setFont(f)
for i, n in enumerate(names):
    x, y = (i % cols) * cell_w, (i // cols) * cell_h
    p.drawPixmap(QRectF(x + 12, y + 8, 48, 48), icons.pixmap(n, "#1E2330", 48, 2.0), QRectF(0, 0, 96, 96))
    p.drawPixmap(QRectF(x + 70, y + 12, 20, 20), icons.pixmap(n, "#1E2330", 20, 2.0), QRectF(0, 0, 40, 40))
    p.drawPixmap(QRectF(x + 66, y + 36, 28, 28), icons.tile(n, "#E5533D", 28), QRectF(0, 0, 56, 56))
    p.setPen(QColor("#687187"))
    p.drawText(QRectF(x + 2, y + 66, cell_w - 4, 18), Qt.AlignCenter, n)
p.end()
out = sys.argv[1] if len(sys.argv) > 1 else "ikonlar.png"
img.save(out)
print(len(names), "ikon →", out)
