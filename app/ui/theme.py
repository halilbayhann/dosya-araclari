"""Açık/koyu tema renkleri ve stil sayfası."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette

LIGHT = {
    "bg": "#F4F6FA", "surface": "#FFFFFF", "surface2": "#F7F8FB", "border": "#E1E5ED", "border_strong": "#C5CBD8",
    "text": "#1B2130", "muted": "#647089", "accent": "#E5533D", "accent_hover": "#CF4330", "accent_soft": "#FDECE9",
    "sidebar": "#FFFFFF", "hover": "#EEF1F6", "selected": "#FDECE9", "input": "#FFFFFF", "ok": "#1E9E5A",
    "ok_soft": "#E6F6ED", "warn_bg": "#FFF6E0", "warn_text": "#8A5A00", "err": "#C23B2C", "err_soft": "#FDECEA",
    "canvas": "#E9ECF2",
}
DARK = {
    "bg": "#14161B", "surface": "#1D2027", "surface2": "#23272F", "border": "#2E333D", "border_strong": "#454B58",
    "text": "#E7E9EF", "muted": "#9AA2B4", "accent": "#F2654E", "accent_hover": "#FF7A63", "accent_soft": "#3A2523",
    "sidebar": "#191C22", "hover": "#272B34", "selected": "#3A2523", "input": "#171A20", "ok": "#3CCB7F",
    "ok_soft": "#1C3327", "warn_bg": "#3A3020", "warn_text": "#F4C56A", "err": "#FF7A6B", "err_soft": "#3B2321",
    "canvas": "#0F1115",
}

C = dict(LIGHT)


def is_dark(mode: str) -> bool:
    if mode == "dark":
        return True
    if mode == "light":
        return False
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except Exception:
        return False


def _arrow(direction: str, color: str) -> str:
    """Açılır liste/sayı kutusu okları için küçük PNG üretir (stil sayfası yalnızca resim kabul ediyor)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter, QPen
    from ..paths import data_dir
    d = data_dir() / "ui"
    d.mkdir(exist_ok=True)
    path = d / f"ok_{direction}_{color.lstrip('#')}.png"
    if not path.exists():
        img = QImage(32, 32, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 3.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        pts = [QPointF(8, 12), QPointF(16, 20), QPointF(24, 12)] if direction == "down" else \
            [QPointF(8, 20), QPointF(16, 12), QPointF(24, 20)]
        p.drawPolyline(pts)
        p.end()
        img.save(str(path))
    return path.as_posix()


def _check(color: str) -> str:
    """Onay kutusu işareti (beyaz tik) için küçük PNG."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QImage, QPainter, QPen
    from ..paths import data_dir
    d = data_dir() / "ui"
    d.mkdir(exist_ok=True)
    path = d / f"tik_{color.lstrip('#')}.png"
    if not path.exists():
        img = QImage(36, 36, QImage.Format_ARGB32)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(color), 4.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPointF(8, 19), QPointF(15, 26), QPointF(28, 11)])
        p.end()
        img.save(str(path))
    return path.as_posix()


def apply(app, mode: str = "system"):
    C.clear()
    C.update(DARK if is_dark(mode) else LIGHT)
    C["arrow_down"] = _arrow("down", C["muted"])
    C["arrow_up"] = _arrow("up", C["muted"])
    C["check_img"] = _check("#FFFFFF")
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(C["bg"]))
    pal.setColor(QPalette.WindowText, QColor(C["text"]))
    pal.setColor(QPalette.Base, QColor(C["input"]))
    pal.setColor(QPalette.AlternateBase, QColor(C["surface2"]))
    pal.setColor(QPalette.Text, QColor(C["text"]))
    pal.setColor(QPalette.Button, QColor(C["surface"]))
    pal.setColor(QPalette.ButtonText, QColor(C["text"]))
    pal.setColor(QPalette.Highlight, QColor(C["accent"]))
    pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ToolTipBase, QColor(C["surface"]))
    pal.setColor(QPalette.ToolTipText, QColor(C["text"]))
    pal.setColor(QPalette.PlaceholderText, QColor(C["muted"]))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor(C["muted"]))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(C["muted"]))
    app.setPalette(pal)
    app.setStyleSheet(stylesheet())
    try:
        from . import icons
        icons.refresh()
    except Exception:
        pass


def stylesheet() -> str:
    c = C
    return f"""
    QWidget {{ font-family: 'Segoe UI'; font-size: 10pt; color: {c['text']}; }}
    QMainWindow, #Page {{ background: {c['bg']}; }}
    #Sidebar {{ background: {c['sidebar']}; border-right: 1px solid {c['border']}; }}
    #AppTitle {{ font-size: 12.5pt; font-weight: 700; }}
    #SideCaption {{ color: {c['muted']}; font-size: 8pt; font-weight: 700; padding: 10px 12px 2px 12px; }}
    #NavButton {{ text-align: left; padding: 7px 10px; border: none; border-radius: 8px; background: transparent; }}
    #NavButton:hover {{ background: {c['hover']}; }}
    #NavButton:checked {{ background: {c['selected']}; color: {c['accent']}; font-weight: 600; }}
    #H1 {{ font-size: 17pt; font-weight: 700; }}
    #H2 {{ font-size: 11.5pt; font-weight: 700; }}
    #Muted {{ color: {c['muted']}; }}
    #SectionTitle {{ font-size: 10.5pt; font-weight: 700; color: {c['text']}; padding-top: 8px; }}
    #SectionCount {{ color: {c['muted']}; font-size: 9pt; padding-top: 9px; }}
    #Card {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
    #Card:hover {{ border: 1px solid {c['accent']}; background: {c['surface']}; }}
    #CardTitle {{ font-weight: 600; font-size: 10.5pt; background: transparent; }}
    #CardDesc {{ color: {c['muted']}; font-size: 9pt; background: transparent; }}
    #Panel {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
    #Banner {{ background: {c['warn_bg']}; color: {c['warn_text']}; border-radius: 8px; padding: 8px 12px; }}
    #DropBanner {{ background: {c['accent_soft']}; border-radius: 8px; padding: 8px 12px; }}
    #OkBanner {{ background: {c['ok_soft']}; border-radius: 8px; padding: 8px 12px; }}
    #ErrBanner {{ background: {c['err_soft']}; color: {c['err']}; border-radius: 8px; padding: 8px 12px; }}
    #OptLabel {{ color: {c['muted']}; font-size: 9pt; font-weight: 600; }}
    #Help {{ color: {c['muted']}; font-size: 8.5pt; }}
    #Strong {{ font-weight: 600; }}
    #Badge {{ background: {c['hover']}; color: {c['muted']}; border-radius: 9px; padding: 1px 8px; font-size: 8.5pt; }}
    QPushButton {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 6px 12px; }}
    QPushButton:hover {{ background: {c['hover']}; border-color: {c['border_strong']}; }}
    QPushButton:pressed {{ background: {c['border']}; }}
    QPushButton:disabled {{ color: {c['muted']}; }}
    QPushButton#Primary {{ background: {c['accent']}; color: white; border: none; font-weight: 600; padding: 9px 18px; font-size: 10.5pt; }}
    QPushButton#Primary:hover {{ background: {c['accent_hover']}; }}
    QPushButton#Primary:disabled {{ background: {c['border']}; color: {c['muted']}; }}
    QPushButton#Chip {{ border-radius: 14px; padding: 4px 12px; }}
    QPushButton#Chip:checked {{ background: {c['accent']}; color: white; border-color: {c['accent']}; }}
    QPushButton#Link {{ border: none; background: transparent; color: {c['accent']}; padding: 2px 4px; }}
    QPushButton#Link:hover {{ text-decoration: underline; }}
    QPushButton#Ghost {{ border: none; background: transparent; padding: 4px 6px; }}
    QPushButton#Ghost:hover {{ background: {c['hover']}; }}
    QPushButton::menu-indicator {{ image: url({c['arrow_down']}); width: 10px; height: 10px;
        subcontrol-origin: padding; subcontrol-position: center right; right: 8px; }}
    QToolButton {{ border: 1px solid transparent; border-radius: 7px; padding: 5px; background: transparent; }}
    QToolButton:hover {{ background: {c['hover']}; border-color: {c['border']}; }}
    QToolButton:pressed {{ background: {c['border']}; }}
    QToolButton:checked {{ background: {c['selected']}; border-color: {c['accent']}; color: {c['accent']}; }}
    QToolButton:disabled {{ color: {c['muted']}; }}
    QToolButton::menu-indicator {{ image: none; }}
    QToolButton#Star {{ border: none; padding: 2px; background: transparent; }}
    QToolButton#Star:hover {{ background: {c['hover']}; }}
    #ToolBar {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    #ToolBarSep {{ background: {c['border']}; max-width: 1px; min-width: 1px; margin: 5px 4px; }}
    #ToolBarLabel {{ color: {c['muted']}; font-size: 8.5pt; background: transparent; }}
    QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
        background: {c['input']}; border: 1px solid {c['border']}; border-radius: 7px; padding: 5px 8px;
        selection-background-color: {c['accent']}; selection-color: white; }}
    QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
    QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {c['muted']}; background: {c['surface2']}; }}
    QComboBox {{ padding-right: 26px; }}
    QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 24px; border: none; }}
    QComboBox::down-arrow {{ image: url({c['arrow_down']}); width: 11px; height: 11px; }}
    QSpinBox, QDoubleSpinBox {{ padding-right: 22px; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right;
        width: 20px; border: none; background: transparent; margin-top: 2px; }}
    QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right;
        width: 20px; border: none; background: transparent; margin-bottom: 2px; }}
    QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
    QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{ background: {c['hover']}; border-radius: 4px; }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({c['arrow_up']}); width: 9px; height: 9px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({c['arrow_down']}); width: 9px; height: 9px; }}
    QComboBox QAbstractItemView {{ background: {c['surface']}; border: 1px solid {c['border']}; selection-background-color: {c['selected']}; selection-color: {c['text']}; outline: none; }}
    QListWidget, QTableWidget, QTreeWidget, QTableView, QTreeView {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; outline: none; }}
    QListWidget::item {{ border-radius: 6px; padding: 4px; }}
    QListWidget::item:selected {{ background: {c['selected']}; color: {c['text']}; }}
    QListWidget::item:hover {{ background: {c['hover']}; }}
    QTreeWidget::item, QTableWidget::item {{ padding: 4px; }}
    QTreeWidget::item:selected, QTableWidget::item:selected {{ background: {c['selected']}; color: {c['text']}; }}
    QTableWidget {{ gridline-color: {c['border']}; }}
    QHeaderView::section {{ background: {c['surface2']}; border: none; border-bottom: 1px solid {c['border']}; padding: 6px; font-weight: 600; }}
    QTableCornerButton::section {{ background: {c['surface2']}; border: none; }}
    QProgressBar {{ background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 6px; text-align: center; height: 18px; }}
    QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
    QScrollArea {{ border: none; background: transparent; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {c['muted']}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 3px; min-width: 30px; }}
    QScrollBar::handle:horizontal:hover {{ background: {c['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {c['border_strong']}; border-radius: 4px; background: {c['input']}; }}
    QCheckBox::indicator:hover {{ border-color: {c['accent']}; }}
    QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url({c['check_img']}); }}
    QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid {c['border_strong']}; border-radius: 8px; background: {c['input']}; }}
    QRadioButton::indicator:hover {{ border-color: {c['accent']}; }}
    QRadioButton::indicator:checked {{ width: 6px; height: 6px; border: 5px solid {c['accent']}; background: #FFFFFF; }}
    QTabWidget::pane {{ border: 1px solid {c['border']}; border-radius: 8px; background: {c['surface']}; }}
    QTabBar::tab {{ padding: 6px 14px; border: none; background: transparent; }}
    QTabBar::tab:selected {{ color: {c['accent']}; border-bottom: 2px solid {c['accent']}; font-weight: 600; }}
    QSplitter::handle {{ background: transparent; }}
    QMenu {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 5px; }}
    QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {c['hover']}; color: {c['text']}; }}
    QMenu::item:disabled {{ color: {c['muted']}; }}
    QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 8px; }}
    QMenu::icon {{ padding-left: 8px; }}
    QToolTip {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border_strong']}; padding: 4px 6px; border-radius: 4px; }}
    QGraphicsView {{ background: {c['canvas']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    QDialog {{ background: {c['bg']}; }}
    #RowPanel {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; }}
    #RowPanel[active="true"] {{ border: 1px solid {c['accent']}; }}
    QListWidget#RowList {{ background: transparent; border: none; }}
    #RowName {{ font-weight: 700; font-size: 11pt; background: transparent; border: 1px solid transparent; padding: 3px 6px; }}
    #RowName:hover {{ border: 1px solid {c['border']}; }}
    #RowName:focus {{ border: 1px solid {c['accent']}; background: {c['input']}; }}
    #DropZone {{ border: 2px dashed {c['border']}; border-radius: 12px; background: transparent; }}
    #DropZone:hover, #DropZone[hot="true"] {{ border-color: {c['accent']}; background: {c['accent_soft']}; }}
    QListWidget#Thumbs {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    QListWidget#Thumbs::item {{ border-radius: 8px; padding: 4px; color: {c['muted']}; }}
    QListWidget#Thumbs::item:selected {{ background: {c['selected']}; color: {c['accent']}; }}
    #FindBar {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; }}
    QListWidget#Results {{ background: {c['surface2']}; border: 1px solid {c['border']}; border-radius: 8px; }}
    QListWidget#Results::item {{ padding: 5px 6px; }}
    """
