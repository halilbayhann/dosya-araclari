"""PDF Sayfa Düzenleyici ana penceresi."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QCursor, QIcon, QImage, QKeySequence, QPainter, QTransform
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QListWidget,
                               QListWidgetItem, QMainWindow, QMenu, QMessageBox, QProgressDialog, QPushButton,
                               QScrollArea, QSlider, QVBoxLayout, QWidget)

from ..core import ToolError, safe_name, unique_path
from ..paths import data_dir
from ..settings import settings
from ..ui import icons, theme
from ..ui.widgets import FlowLayout, label, pixmap_from_fitz, push, reveal
from ..utils import IMAGE_EXTS
from . import STUDIO_NAME
from .model import Workspace
from .thumbs import ThumbService
from .model import SaveOptions
from .views import (DropZone, HelpDialog, InterleaveDialog, PageDelegate, PreviewDialog, RowWidget, SaveOptionsDialog,
                    SplitDialog, badge_pixmap, color_dot, rotated)

SESSION_FILE = "sayfa_duzenleyici_oturum.json"


def ic(name: str):
    """Menü satırı ikonu (ana programla aynı çizgi ikon seti)."""
    return icons.themed(name, "text", 16)
FILE_FILTER = "PDF ve resimler (*.pdf " + " ".join("*" + e for e in IMAGE_EXTS) + ");;Tüm dosyalar (*.*)"


class StudioWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        from ..shell import studio_icon_path
        self.setWindowTitle(STUDIO_NAME)
        self.setWindowIcon(QIcon(str(studio_icon_path())))
        self.resize(1360, 860)
        self.setMinimumSize(980, 620)
        self.ws = Workspace()
        self.ws.options = SaveOptions.from_dict(settings.get("studio_save_opts"))
        self.thumbs = ThumbService(self)
        self.thumbs.updated.connect(self._repaint_lists)
        self.thumb_size = int(settings.get("studio_thumb") or 150)
        self.delegate = PageDelegate(self)
        self.rows: dict[str, RowWidget] = {}
        self.registered: set[int] = set()
        self.active_row: str | None = None
        self.clipboard = []
        self.saved: dict[str, tuple] = {}
        self.last_saved: Path | None = None
        self._pending_files: list[str] = []
        self._pending_timer = QTimer(self)
        self._pending_timer.setSingleShot(True)
        self._pending_timer.timeout.connect(self._flush_files)
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.timeout.connect(self.save_session)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.timeout.connect(self._autoscroll_tick)
        self._build()
        self._shortcuts()
        QApplication.instance().aboutToQuit.connect(self.thumbs.stop)
        geo = settings.get("studio_geometry")
        if geo:
            self.restoreGeometry(QByteArray.fromBase64(geo.encode("ascii")))
        self._update_opts_label()
        self.refresh()

    # ================================================================ arayüz
    def _build(self):
        central = QWidget()
        central.setObjectName("Page")
        h = QHBoxLayout(central)
        h.setContentsMargins(14, 12, 14, 10)
        h.setSpacing(12)

        # sol: kaynak dosyalar
        side = QFrame()
        side.setObjectName("Panel")
        side.setFixedWidth(220)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(12, 12, 12, 12)
        sv.addWidget(label("Kaynak dosyalar", "H2"))
        self.src_list = QListWidget()
        self.src_list.setIconSize(QSize(14, 14))
        self.src_list.setWordWrap(True)
        self.src_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.src_list.itemDoubleClicked.connect(self._select_source_pages)
        self.src_list.setToolTip("Çift tıklayınca bu dosyanın tüm sayfaları seçilir")
        sv.addWidget(self.src_list, 1)
        b = push("Dosya ekle", "plus")
        b.clicked.connect(self.add_dialog)
        sv.addWidget(b)
        rm = QPushButton("Seçili dosyayı kaldır")
        rm.setToolTip("Soldaki listede seçili dosyadan gelen tüm sayfaları belgelerden çıkarır")
        rm.clicked.connect(self._remove_source)
        sv.addWidget(rm)
        sv.addSpacing(8)
        sv.addWidget(label(
            "<b>İpuçları</b><br>• Sayfaları sürükleyip satır içinde ya da satırlar arasında taşıyın.<br>"
            "• <b>Ctrl</b> basılı bırakırsanız kopyalanır.<br>• Çift tık: büyük önizleme · sağ tık: işlemler.<br>"
            "• Her satır ayrı bir PDF olarak kaydedilir.", "Help", wrap=True))
        hb = push("Nasıl kullanılır? (F1)", "help")
        hb.clicked.connect(self.show_help)
        sv.addWidget(hb)
        h.addWidget(side)

        # sağ: araç çubuğu + satırlar
        right = QVBoxLayout()
        right.setSpacing(8)

        def btn(bar, icon_name, text, fn, tip, primary=False):
            x = push(text, icon_name, primary=primary, tip=tip)
            x.clicked.connect(fn)
            bar.addWidget(x)
            return x

        # 1. satır: dosya ve belge işlemleri (solda; dar pencerede alt satıra kayar) + kaydetme (sağda)
        top = QHBoxLayout()
        top.setSpacing(6)
        left_w = QWidget()
        left = FlowLayout(left_w, spacing=6)
        btn(left, "folder_open", "Dosya ekle", self.add_dialog, "PDF ya da resim ekle — her dosya yeni bir belge satırı olur (Ctrl+O)")
        self.recent_btn = push("Son", "clock")
        self.recent_btn.setToolTip("Son kullanılan dosyalar")
        self.recent_menu = QMenu(self)
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        self.recent_btn.setMenu(self.recent_menu)
        left.addWidget(self.recent_btn)
        btn(left, "file_plus", "Yeni belge", self.new_empty_row, "Boş bir belge satırı ekle; sayfaları içine sürükleyin")
        btn(left, "merge", "Birleştir", self.merge_all, "Tüm belgeleri sırasıyla tek belgede birleştir")
        btn(left, "swap", "Önlü-arkalı", self.interleave, "Önlü-arkalı taranmış sayfaları doğru sıraya diz")
        top.addWidget(left_w, 1)
        self.undo_btn = btn(top, "undo", "", self.undo, "Geri al (Ctrl+Z)")
        self.redo_btn = btn(top, "redo", "", self.redo, "Yinele (Ctrl+Y)")
        btn(top, "printer", "Yazdır", lambda: self.print_row(), "Etkin belgeyi yazdır (Ctrl+P)")
        self.opts_btn = btn(top, "settings", "Ayarlar", self.edit_options, "Kaydetme ayarları: sıkıştırma, A4, sayfa no., şifre")
        btn(top, "save", "Tümünü kaydet", self.save_all, "Her belgeyi ayrı PDF olarak bir klasöre kaydet (Ctrl+S)",
            primary=True)
        right.addLayout(top)

        # 2. satır: seçim ve seçili sayfa işlemleri (dar pencerede alt satıra kayar)
        bar_w = QWidget()
        bar = FlowLayout(bar_w, spacing=4)
        self.select_btn = push("Seç", "tick_box")
        self.select_btn.setToolTip("Tek/çift sayfalar, aralık, boş sayfalar… (etkin belgede)")
        self.select_menu = QMenu(self)
        self.select_menu.aboutToShow.connect(self._fill_select_menu)
        self.select_btn.setMenu(self.select_menu)
        bar.addWidget(self.select_btn)
        bar.addWidget(label(" →", "Muted"))
        btn(bar, "back", "Öne al", lambda: self.shift(-1), "Seçili sayfayı bir sıra öne al (Ctrl+←)")
        btn(bar, "forward", "Arkaya al", lambda: self.shift(1), "Seçili sayfayı bir sıra arkaya al (Ctrl+→)")
        btn(bar, "rotate_left", "Sola döndür", lambda: self.rotate(-90), "Seçili sayfaları sola döndür (Ctrl+L)")
        btn(bar, "rotate", "Sağa döndür", lambda: self.rotate(90), "Seçili sayfaları sağa döndür (Ctrl+R)")
        btn(bar, "copy", "Çoğalt", self.duplicate, "Seçili sayfaların kopyasını hemen yanına ekle (Ctrl+D)")
        btn(bar, "file", "Boş sayfa", self.insert_blank, "Seçili sayfanın arkasına boş sayfa ekle")
        btn(bar, "scissors", "Buradan böl", self.split_here, "Seçili sayfadan itibaren belgeyi ikiye böl (Ctrl+B)")
        btn(bar, "file_out", "Yeni belgeye taşı", lambda: self.extract(False), "Seçili sayfaları yeni bir belgeye taşı (Ctrl+E)")
        btn(bar, "trash", "Sil", self.delete, "Seçili sayfaları sil (Delete)")
        right.addWidget(bar_w)

        self.banner = QFrame()
        self.banner.setObjectName("DropBanner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 6, 8, 6)
        self.banner_text = label("", None, wrap=True)
        bl.addWidget(self.banner_text, 1)
        self.banner_btn = QPushButton()
        self.banner_btn.clicked.connect(self._banner_action)
        bl.addWidget(self.banner_btn)
        close = push("", "close")
        close.setFixedWidth(32)
        close.clicked.connect(self.banner.hide)
        bl.addWidget(close)
        self.banner.hide()
        right.addWidget(self.banner)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        self.rows_lay = QVBoxLayout(body)
        self.rows_lay.setContentsMargins(0, 0, 6, 0)
        self.rows_lay.setSpacing(10)
        self.empty_hint = label("", "Muted")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setText("<b>Başlamak için PDF dosyalarını buraya "
                                "sürükleyin</b><br>ya da 'Dosya ekle'ye tıklayın. Her dosya ayrı bir satır olur; "
                                "sayfaları satırlar arasında istediğiniz gibi taşıyabilirsiniz.")
        self.empty_hint.setMinimumHeight(220)
        self.rows_lay.addWidget(self.empty_hint)
        self.dropzone = DropZone(self)
        self.dropzone.clicked.connect(self.new_empty_row)
        self.rows_lay.addWidget(self.dropzone)
        self.rows_lay.addStretch(1)
        self.scroll.setWidget(body)
        right.addWidget(self.scroll, 1)

        status = QHBoxLayout()
        self.status = label("", "Muted")
        status.addWidget(self.status, 1)
        self.opts_lbl = QPushButton()
        self.opts_lbl.setObjectName("Link")
        icons.bind(self.opts_lbl, "settings", "accent", 15)
        self.opts_lbl.setToolTip("Kaydetme ayarlarını değiştir")
        self.opts_lbl.clicked.connect(self.edit_options)
        status.addWidget(self.opts_lbl)
        self.show_btn = push("Kaydedileni göster", "folder_open")
        self.show_btn.clicked.connect(lambda: self.last_saved and reveal(self.last_saved))
        self.show_btn.hide()
        status.addWidget(self.show_btn)
        status.addWidget(label("Küçük resim boyutu", "Muted"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(80, 300)
        self.zoom.setValue(self.thumb_size)
        self.zoom.setFixedWidth(130)
        self.zoom.valueChanged.connect(self._set_thumb)
        status.addWidget(self.zoom)
        right.addLayout(status)
        h.addLayout(right, 1)
        self.setCentralWidget(central)
        self.setAcceptDrops(True)

    def _shortcuts(self):
        keys = [
            (QKeySequence.Open, self.add_dialog), (QKeySequence.Undo, self.undo), (QKeySequence.Redo, self.redo),
            ("Ctrl+Y", self.redo), (QKeySequence.Delete, self.delete), ("Ctrl+D", self.duplicate),
            (QKeySequence.Copy, self.copy), (QKeySequence.Paste, self.paste), (QKeySequence.Cut, self.cut),
            (QKeySequence.SelectAll, self.select_all), ("Ctrl+R", lambda: self.rotate(90)),
            ("Ctrl+L", lambda: self.rotate(-90)), (QKeySequence.Save, self.save_all), ("Ctrl+B", self.split_here),
            ("Ctrl+E", lambda: self.extract(False)), ("Space", self.preview_selected),
            ("Ctrl+Left", lambda: self.shift(-1)), ("Ctrl+Right", lambda: self.shift(1)),
            ("Ctrl+Home", lambda: self.move_to_edge(start=True)), ("Ctrl+End", lambda: self.move_to_edge(start=False)),
            ("F1", self.show_help), (QKeySequence.Print, lambda: self.print_row()), ("Esc", self.clear_selection),
            ("Ctrl+I", self.invert_selection),
        ]
        for seq, fn in keys:
            a = QAction(self)
            a.setShortcut(QKeySequence(seq))
            a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(fn)
            self.addAction(a)

    # ================================================================ model ↔ görünüm
    def ref(self, uid):
        try:
            row, i = self.ws.locate(uid)
            return row.pages[i]
        except KeyError:
            return None

    def grid_size(self) -> QSize:
        return QSize(self.thumb_size + 30, self.thumb_size + 62)

    def render_px(self) -> int:
        px = int(self.thumb_size * self.devicePixelRatioF())
        return ((px + 39) // 40) * 40

    def refresh(self, select: list[str] | set[str] | None = None):
        sel = set(select) if select is not None else set(self.selected_uids())
        for s in self.ws.sources.values():
            if s.id not in self.registered:
                self.thumbs.register(s)
                self.registered.add(s.id)
        live = {r.uid for r in self.ws.rows}
        for uid in list(self.rows):
            if uid not in live:
                w = self.rows.pop(uid)
                self.rows_lay.removeWidget(w)
                w.deleteLater()
        for r in self.ws.rows:
            w = self.rows.get(r.uid)
            if w is None:
                w = RowWidget(self, r)
                self.rows[r.uid] = w
            self.rows_lay.removeWidget(w)
        for k, r in enumerate(self.ws.rows):
            w = self.rows[r.uid]
            self.rows_lay.insertWidget(k + 1, w)
            w.update_from(r, sel, self.saved.get(r.uid) == (tuple(r.pages), r.nup, r.name))
            w.set_active(r.uid == self.active_row)
        self.empty_hint.setVisible(not self.ws.rows)
        self._refresh_sources()
        self.undo_btn.setEnabled(bool(self.ws.undo_stack))
        self.redo_btn.setEnabled(bool(self.ws.redo_stack))
        self.selection_changed()
        self._autosave.start(800)

    def _refresh_sources(self):
        self.src_list.clear()
        for s in self.ws.visible_sources():
            it = QListWidgetItem(QIcon(color_dot(s.color)), f"{s.name}\n{s.page_count} sayfa")
            it.setData(Qt.UserRole, s.id)
            it.setToolTip(str(s.path))
            self.src_list.addItem(it)

    def _repaint_lists(self):
        for w in self.rows.values():
            w.list.viewport().update()

    def _set_thumb(self, v):
        self.thumb_size = v
        settings.set("studio_thumb", v)
        for w in self.rows.values():
            w.list.apply_grid()

    def selection_changed(self):
        sel = len(self.selected_uids())
        n = self.ws.total_pages()
        docs = len([r for r in self.ws.rows if r.pages])
        txt = f"{docs} belge · {n} sayfa" + (f" · {sel} sayfa seçili" if sel else "")
        if n:
            txt += "   —   Ctrl+sürükle: kopyala · çift tık: önizle"
        self.status.setText(txt)

    # ================================================================ seçim
    def selected_uids(self) -> list[str]:
        out = []
        for r in self.ws.rows:
            w = self.rows.get(r.uid)
            if w:
                out.extend(w.list.selected_uids())
        return out

    def clear_selection(self, except_list=None):
        for w in self.rows.values():
            if w.list is not except_list:
                w.list.blockSignals(True)
                w.list.clearSelection()
                w.list.blockSignals(False)
        self.selection_changed()

    def select_all(self):
        lists = [self.rows[self.active_row].list] if self.active_row in self.rows else \
            [w.list for w in self.rows.values()]
        for lst in lists:
            lst.selectAll()

    def set_active_row(self, uid):
        if self.active_row != uid:
            self.active_row = uid
            for k, w in self.rows.items():
                w.set_active(k == uid)

    def _need_selection(self) -> list[str]:
        uids = self.selected_uids()
        if not uids:
            self.flash("Önce bir ya da daha fazla sayfa seçin (tıklayın; Ctrl/Shift ile çoklu seçim).")
        return uids

    def flash(self, text: str):
        self.status.setText("ℹ " + text)

    # ================================================================ dosyalar
    def add_dialog(self):
        files, _ = QFileDialog.getOpenFileNames(self, "PDF ya da resim seçin", str(self.ws.default_folder()),
                                                FILE_FILTER)
        if files:
            self.add_files(files)

    def add_files(self, paths, row_uid=None, index=None):
        files = []
        for p in paths:
            p = Path(p)
            files.extend(sorted(x for x in p.iterdir() if x.suffix.lower() in (".pdf",) + IMAGE_EXTS)
                         if p.is_dir() else [p])
        if not files:
            return
        new_rows, errors = self.ws.add_files(files, row_uid, index)
        opened = {s.path for s in self.ws.sources.values()}
        self._remember_files([f for f in files if f in opened])
        self.refresh()
        if new_rows:
            self.set_active_row(new_rows[-1])
            QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(self.rows[new_rows[-1]], 0, 40))
        if errors:
            self.show_banner("⚠ Eklenemeyen dosyalar: " + " · ".join(errors[:4]) +
                             ("<br>Şifreli PDF'lerin şifresini Dosya Araçları'ndaki 'Şifre Kaldır' ile açabilirsiniz."
                              if any("şifreli" in e for e in errors) else ""))

    def queue_files(self, files):
        self._pending_files.extend(files)
        self._pending_timer.start(400)

    def _flush_files(self):
        files, self._pending_files = self._pending_files, []
        if files:
            self.add_files(files)
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def _remove_source(self):
        it = self.src_list.currentItem()
        if not it:
            self.flash("Soldaki listeden bir dosya seçin.")
            return
        sid = it.data(Qt.UserRole)
        name = self.ws.sources[sid].name
        if QMessageBox.question(self, "Kaldır", f"'{name}' dosyasından gelen tüm sayfalar belgelerden kaldırılsın mı?\n"
                                "(Dosyanın kendisi silinmez. Ctrl+Z ile geri alabilirsiniz.)") == QMessageBox.Yes:
            self.ws.remove_source(sid)
            self.refresh()

    def _select_source_pages(self, it):
        sid = it.data(Qt.UserRole)
        uids = {p.uid for r in self.ws.rows for p in r.pages if p.src == sid}
        self.refresh(select=uids)

    # ================================================================ sayfa işlemleri
    def do_move(self, uids, row_uid, index, copy=False):
        if row_uid not in {r.uid for r in self.ws.rows}:
            return
        moved = self.ws.move(uids, row_uid, index, copy)
        self.set_active_row(row_uid)
        self.refresh(select=moved)

    def pages_to_new_row(self, uids, copy=False):
        if not uids:
            return
        r = self.ws.extract(uids, copy, at_end=True)
        self.set_active_row(r.uid)
        self.refresh(select=[p.uid for p in r.pages])
        QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(self.rows[r.uid], 0, 40))

    def shift(self, delta: int):
        """Seçili sayfaları (sürüklemeden) bir sıra öne/arkaya alır."""
        uids = self._need_selection()
        if uids:
            row, _ = self.ws.locate(uids[0])
            self.refresh(select=self.ws.shift(uids, delta))
            self._focus_row(row.uid)

    def move_to_edge(self, start: bool):
        uids = self._need_selection()
        if uids:
            row, _ = self.ws.locate(uids[0])
            mine = [u for u in uids if self.ws.locate(u)[0] is row]
            self.refresh(select=self.ws.place(mine, row.uid, 0 if start else len(row.pages)))
            self._focus_row(row.uid)

    def move_to_position(self):
        uids = self._need_selection()
        if not uids:
            return
        row, i = self.ws.locate(uids[0])
        mine = [u for u in uids if self.ws.locate(u)[0] is row]
        n = len(row.pages) - len(mine) + 1
        pos, ok = QInputDialog.getInt(self, "Sıraya taşı",
                                      f"Seçili {len(mine)} sayfa '{row.name}' içinde kaçıncı sıraya gelsin? (1–{n})",
                                      i + 1, 1, n)
        if ok:
            self.refresh(select=self.ws.place(mine, row.uid, pos - 1))
            self._focus_row(row.uid)

    def _focus_row(self, uid):
        w = self.rows.get(uid)
        if w:
            w.list.setFocus()
            sel = w.list.selectedItems()
            if sel:
                w.list.scrollToItem(sel[0])
                self.scroll.ensureWidgetVisible(w.list, 0, 60)

    def rotate(self, d):
        uids = self._need_selection()
        if uids:
            self.ws.rotate(uids, d)
            self.refresh(select=uids)

    def delete(self):
        uids = self._need_selection()
        if uids:
            self.ws.delete(uids)
            self.refresh(select=[])
            self.flash(f"{len(uids)} sayfa silindi (Ctrl+Z ile geri alabilirsiniz).")

    def duplicate(self):
        uids = self._need_selection()
        if uids:
            self.refresh(select=self.ws.duplicate(uids))

    def insert_blank(self, before: bool = False):
        uids = self.selected_uids()
        if uids:
            row, i = self.ws.locate(uids[0] if before else uids[-1])
            idx = i if before else i + 1
        else:
            row = self._target_row()
            idx = len(row.pages)
        self.refresh(select=[self.ws.insert_blank(row.uid, idx)])

    def _target_row(self):
        if self.active_row and self.active_row in {r.uid for r in self.ws.rows}:
            return self.ws.row(self.active_row)
        if self.ws.rows:
            return self.ws.rows[-1]
        return self.ws.new_row()

    def split_here(self):
        uids = self._need_selection()
        if not uids:
            return
        r = self.ws.split_at(uids[0])
        if r is None:
            self.flash("İlk sayfadan bölünemez; bölmek istediğiniz yerin sağındaki sayfayı seçin.")
            return
        self.refresh(select=[])
        self.flash(f"Belge bölündü: '{r.name}' oluşturuldu.")

    def extract(self, copy: bool):
        uids = self._need_selection()
        if uids:
            r = self.ws.extract(uids, copy)
            self.refresh(select=[p.uid for p in r.pages])
            self.flash(f"Seçili sayfalar '{r.name}' belgesine {'kopyalandı' if copy else 'taşındı'}.")

    def copy(self):
        uids = self._need_selection()
        if uids:
            self.clipboard = [self.ref(u) for u in uids]
            self.flash(f"{len(uids)} sayfa kopyalandı. Yapıştırmak için bir sayfa seçip Ctrl+V'ye basın.")

    def cut(self):
        uids = self._need_selection()
        if uids:
            self.clipboard = [self.ref(u) for u in uids]
            self.ws.delete(uids)
            self.refresh(select=[])
            self.flash(f"{len(uids)} sayfa kesildi. Yapıştırmak için Ctrl+V.")

    def paste(self):
        if not self.clipboard:
            return
        uids = self.selected_uids()
        if uids:
            row, i = self.ws.locate(uids[-1])
            idx = i + 1
        else:
            row = self._target_row()
            idx = len(row.pages)
        self.refresh(select=self.ws.paste(self.clipboard, row.uid, idx))

    def merge_all(self):
        if len([r for r in self.ws.rows if r.pages]) < 2:
            self.flash("Birleştirmek için en az iki dolu belge olmalı.")
            return
        self.ws.merge_all()
        self.refresh(select=[])
        self.flash("Tüm belgeler tek belgede birleştirildi (Ctrl+Z ile geri alınabilir).")

    def interleave(self, row_uid=None):
        rows = [r for r in self.ws.rows if r.pages]
        if not rows:
            self.flash("Önce taranmış PDF'leri ekleyin.")
            return
        dlg = InterleaveDialog(self, rows, row_uid or self.active_row)
        if dlg.exec():
            front, back, rev = dlg.values()
            r = self.ws.interleave(front, back, rev)
            self.refresh(select=[])
            self.flash(f"'{r.name}' önlü-arkalı sıraya dizildi.")

    def undo(self):
        if self.ws.undo():
            self.refresh()

    def redo(self):
        if self.ws.redo():
            self.refresh()

    # ================================================================ belge (satır) işlemleri
    def new_empty_row(self):
        r = self.ws.new_row()
        self.set_active_row(r.uid)
        self.refresh(select=[])
        QTimer.singleShot(50, lambda: self.scroll.ensureWidgetVisible(self.rows[r.uid], 0, 40))

    def rename_row(self, uid, name):
        name = name.strip()
        try:
            row = self.ws.row(uid)
        except StopIteration:
            return
        if name and name != row.name:
            row.name = safe_name(name)
            self.refresh()

    def set_nup(self, uid, k):
        self.ws.set_nup(uid, int(k))
        self.refresh()

    def row_menu(self, uid, anchor):
        row = self.ws.row(uid)
        m = QMenu(self)
        m.addAction(ic("eye"), "Çıktıyı önizle", lambda: self.preview_row(uid))
        m.addAction(ic("save"), "Bu belgeyi kaydet", lambda: self.save_row(uid))
        m.addAction(ic("printer"), "Yazdır…", lambda: self.print_row(uid))
        m.addSeparator()
        m.addAction(ic("tick_box"), "Tüm sayfalarını seç", lambda: self.refresh(select=[p.uid for p in row.pages]))
        m.addAction(ic("swap"), "Sayfa sırasını ters çevir", lambda: (self.ws.reverse_row(uid), self.refresh()))
        m.addAction(ic("swap"), "Önlü-arkalı sırala…", lambda: self.interleave(uid))
        m.addAction(ic("scissors"), "Böl / parçalara ayırıp kaydet…", lambda: self.open_split(uid))
        m.addAction(ic("down"), "Aşağıdaki belgeyle birleştir", lambda: (self.ws.merge_down(uid), self.refresh()))
        m.addSeparator()
        m.addAction(ic("up"), "Yukarı taşı", lambda: (self.ws.move_row(uid, -1), self.refresh()))
        m.addAction(ic("down"), "Aşağı taşı", lambda: (self.ws.move_row(uid, 1), self.refresh()))
        m.addAction(ic("copy"), "Kopyasını oluştur", lambda: (self.ws.copy_row(uid), self.refresh()))
        m.addSeparator()
        m.addAction(ic("close"), "Belgeyi kapat (satırı sil)", lambda: (self.ws.remove_row(uid), self.refresh(select=[])))
        m.exec(QCursor.pos())

    def open_split(self, uid):
        row = self.ws.row(uid)
        if len(row.pages) < 2:
            self.flash("Bölmek için belgede en az 2 sayfa olmalı.")
            return
        chosen = set(self.selected_uids())
        sel = [i for i, p in enumerate(row.pages) if p.uid in chosen]
        dlg = SplitDialog(self, row.name, len(row.pages), sel, settings.get("studio_split") or {})
        if not dlg.exec():
            return
        settings.set("studio_split", dlg.memory())
        groups = dlg.groups
        if dlg.action == "screen":
            self.ws.split_groups(uid, groups)
            self.refresh(select=[])
            self.flash(f"'{row.name}' {len(groups)} belgeye bölündü. Her biri ayrı satır; 'Tümünü kaydet' ile kaydedin.")
            return
        base = QFileDialog.getExistingDirectory(self, "Parçalar hangi klasöre kaydedilsin?",
                                                str(self.ws.default_folder()))
        if not base:
            return
        folder = Path(base) / safe_name(f"{row.name}_parcalar")
        k = 2
        while folder.exists() and any(folder.iterdir()):
            folder = Path(base) / safe_name(f"{row.name}_parcalar ({k})")
            k += 1
        try:
            outs = self.ws.save_groups(row, groups, folder)
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Parçalar kaydedilemedi: {e}")
            return
        self._saved_msg(f"✔ {len(outs)} ayrı PDF kaydedildi → {folder}", folder)

    def page_menu(self, pos, row_uid, index):
        uids = self.selected_uids()
        m = QMenu(self)
        if uids:
            m.addAction(ic("eye"), "Önizle\tBoşluk", self.preview_selected)
            mv = m.addMenu(ic("swap"), "Taşı")
            mv.addAction(ic("back"), "Bir sıra öne al\tCtrl+←", lambda: self.shift(-1))
            mv.addAction(ic("forward"), "Bir sıra arkaya al\tCtrl+→", lambda: self.shift(1))
            mv.addAction(ic("first"), "En başa taşı\tCtrl+Home", lambda: self.move_to_edge(True))
            mv.addAction(ic("last"), "En sona taşı\tCtrl+End", lambda: self.move_to_edge(False))
            mv.addAction(ic("hash"), "Şu sıraya taşı…", self.move_to_position)
            m.addSeparator()
            m.addAction(ic("rotate"), "Sağa döndür\tCtrl+R", lambda: self.rotate(90))
            m.addAction(ic("rotate_left"), "Sola döndür\tCtrl+L", lambda: self.rotate(-90))
            m.addAction(ic("refresh"), "180° döndür", lambda: self.rotate(180))
            m.addSeparator()
            m.addAction(ic("copy"), "Çoğalt\tCtrl+D", self.duplicate)
            m.addAction(ic("copy"), "Kopyala\tCtrl+C", self.copy)
            m.addAction(ic("scissors"), "Kes\tCtrl+X", self.cut)
        if self.clipboard:
            m.addAction(ic("paste"), f"Yapıştır ({len(self.clipboard)} sayfa)\tCtrl+V", self.paste)
        if uids:
            m.addSeparator()
            m.addAction(ic("file"), "Önüne boş sayfa ekle", lambda: self.insert_blank(before=True))
            m.addAction(ic("file"), "Arkasına boş sayfa ekle", self.insert_blank)
            m.addSeparator()
            m.addAction(ic("scissors"), "Buradan böl (yeni belge)\tCtrl+B", self.split_here)
            m.addAction(ic("file_out"), "Yeni belgeye taşı\tCtrl+E", lambda: self.extract(False))
            m.addAction(ic("file_out"), "Yeni belgeye kopyala", lambda: self.extract(True))
            m.addSeparator()
            m.addAction(ic("trash"), "Sil\tDelete", self.delete)
        else:
            m.addAction(ic("file"), "Buraya boş sayfa ekle", lambda: (self.refresh(select=[self.ws.insert_blank(row_uid, index)])))
            m.addAction(ic("folder_open"), "Buraya dosya ekle…", lambda: self._add_into(row_uid, index))
        m.exec(pos)

    def _add_into(self, row_uid, index):
        files, _ = QFileDialog.getOpenFileNames(self, "PDF ya da resim seçin", str(self.ws.default_folder()),
                                                FILE_FILTER)
        if files:
            self.add_files(files, row_uid, index)

    # ================================================================ önizleme
    def _render_ref(self, ref, w, h):
        if ref.src is None:
            pw, ph = self.ws.page_size(ref)
            s = min(w / pw, h / ph)
            img = QImage(int(pw * s), int(ph * s), QImage.Format_RGB888)
            img.fill(QColor("#FFFFFF"))
            return img
        page = self.ws.sources[ref.src].doc[ref.index]
        pw, ph = self.ws.page_size(ref)
        z = min(w / pw, h / ph)
        img = pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False))
        return rotated(img, ref.rot)

    def preview_page(self, uid):
        row, i = self.ws.locate(uid)

        def render(k, w, h):
            return self._render_ref(self.ws.row(row.uid).pages[k], w, h)

        def caption(k):
            return self.ws.label(self.ws.row(row.uid).pages[k]) + f"   ·   belge: {row.name}"

        def rot(k, d):
            ref = self.ws.row(row.uid).pages[k]
            self.ws.rotate([ref.uid], d)
            self.refresh()

        PreviewDialog(self, f"Önizleme — {row.name}", len(row.pages), render, caption, i, rot).exec()

    def preview_selected(self):
        uids = self.selected_uids()
        if uids:
            self.preview_page(uids[0])

    def preview_row(self, uid):
        row = self.ws.row(uid)
        if not row.pages:
            self.flash("Belge boş.")
            return
        doc = self.ws.build(row)

        def render(k, w, h):
            page = doc[k]
            z = min(w / page.rect.width, h / page.rect.height)
            return pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False))

        title = f"Çıktı önizlemesi — {row.name}.pdf" + (f" (kâğıt başına {row.nup} sayfa)" if row.nup > 1 else "")
        PreviewDialog(self, title, doc.page_count, render, lambda k: f"çıktı sayfası {k + 1}").exec()
        doc.close()

    def drag_pixmap(self, uids):
        ref = self.ref(uids[0])
        pm = self.thumbs.get(ref.src, ref.index, self.render_px()) if ref and ref.src is not None else None
        if pm is not None and not pm.isNull() and ref.rot:
            pm = pm.transformed(QTransform().rotate(ref.rot))
        w = 96
        hgt = int(w * 1.3)
        if pm is not None and not pm.isNull():
            hgt = int(w * pm.height() / max(1, pm.width()))
        return badge_pixmap(pm, len(uids), QSize(w + 12, hgt + 12))

    # ================================================================ kaydetme
    def save_row(self, uid):
        row = self.ws.row(uid)
        if not row.pages:
            self.flash("Belge boş; kaydedilecek sayfa yok.")
            return
        default = unique_path(self.ws.default_folder() / f"{safe_name(row.name)}.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Belgeyi kaydet", str(default), "PDF (*.pdf)")
        if not path:
            return
        try:
            self.ws.save_row(row, Path(path))
        except ToolError as e:
            QMessageBox.warning(self, "Kaydedilemedi", str(e))
            return
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Dosya kaydedilemedi: {e}")
            return
        self.saved[uid] = (tuple(row.pages), row.nup, row.name)
        self._saved_msg(f"✔ Kaydedildi: {Path(path).name}", Path(path))

    def save_all(self):
        rows = [r for r in self.ws.rows if r.pages]
        if not rows:
            self.flash("Kaydedilecek sayfa yok.")
            return
        folder = QFileDialog.getExistingDirectory(self, f"{len(rows)} belge hangi klasöre kaydedilsin?",
                                                  str(self.ws.default_folder()))
        if not folder:
            return
        try:
            outs = self.ws.save_all(Path(folder))
        except Exception as e:
            QMessageBox.warning(self, "Kaydedilemedi", f"Kaydetme sırasında hata: {e}")
            return
        for r in rows:
            self.saved[r.uid] = (tuple(r.pages), r.nup, r.name)
        self._saved_msg(f"✔ {len(outs)} belge kaydedildi: " + ", ".join(p.name for p in outs[:4]) +
                        (" …" if len(outs) > 4 else ""), outs[0] if len(outs) == 1 else Path(folder))

    def _saved_msg(self, text, path):
        self.last_saved = path
        self.refresh()
        self.status.setText(text)
        self.show_btn.show()

    # ================================================================ oturum
    def session_path(self) -> Path:
        return data_dir() / SESSION_FILE

    def save_session(self):
        try:
            self.session_path().write_text(self.ws.to_json(), encoding="utf-8")
        except OSError:
            pass

    def restore_session(self):
        p = self.session_path()
        if not p.exists():
            return
        try:
            missing = self.ws.load_json(p.read_text(encoding="utf-8"))
        except Exception:
            return
        if not self.ws.rows:
            return
        self.refresh(select=[])
        msg = f"↺ Son çalışmanız geri yüklendi ({len(self.ws.rows)} belge, {self.ws.total_pages()} sayfa)."
        if missing:
            msg += f" Bulunamayan dosyalar: {', '.join(missing[:3])}."
        self.show_banner(msg, "Yeni çalışma başlat", self._new_session)

    def _new_session(self):
        self.ws.clear()
        self.saved.clear()
        self.refresh(select=[])
        self.banner.hide()
        self.flash("Yeni çalışma başlatıldı. Önceki çalışmaya Ctrl+Z ile dönebilirsiniz.")

    def show_banner(self, text, button: str | None = None, action=None):
        self.banner_text.setText(text)
        self._banner_cb = action
        self.banner_btn.setVisible(bool(button))
        if button:
            self.banner_btn.setText(button)
        self.banner.show()

    def _banner_action(self):
        if getattr(self, "_banner_cb", None):
            self._banner_cb()

    # ================================================================ akıllı seçim
    def _scope_rows(self):
        if self.active_row and self.active_row in self.rows:
            return [self.ws.row(self.active_row)]
        return list(self.ws.rows)

    def select_where(self, pred, what: str):
        rows = self._scope_rows()
        if not rows or not any(r.pages for r in rows):
            self.flash("Önce bir belge ekleyin.")
            return
        count = 0
        first_hit = None
        for w in self.rows.values():
            w.list.blockSignals(True)
            w.list.clearSelection()
        for r in rows:
            lst = self.rows[r.uid].list
            for i, ref in enumerate(r.pages):
                if pred(i, ref):
                    lst.item(i).setSelected(True)
                    count += 1
                    if first_hit is None:
                        first_hit = lst.item(i)
        for w in self.rows.values():
            w.list.blockSignals(False)
        self.selection_changed()
        where = f"'{rows[0].name}'" if len(rows) == 1 else "tüm belgeler"
        self.flash(f"{where} içinde {count} sayfa seçildi ({what}).")
        if first_hit is not None:
            lst = first_hit.listWidget()
            self.scroll.ensureVisible(0, lst.mapTo(self.scroll.widget(), lst.visualItemRect(first_hit).topLeft()).y(),
                                      0, 80)

    def _fill_select_menu(self):
        m = self.select_menu
        m.clear()
        rows = self._scope_rows()
        scope = f"etkin belge: {rows[0].name}" if len(rows) == 1 else "tüm belgeler"
        head = m.addAction(f"Kapsam — {scope}")
        head.setEnabled(False)
        m.addSeparator()
        m.addAction("Tümünü seç\tCtrl+A", lambda: self.select_where(lambda i, r: True, "tümü"))
        m.addAction("Seçimi kaldır\tEsc", self.clear_selection)
        m.addAction("Seçimi tersine çevir\tCtrl+I", self.invert_selection)
        m.addSeparator()
        m.addAction("Tek sayfalar (1, 3, 5…)", lambda: self.select_where(lambda i, r: i % 2 == 0, "tek sayfalar"))
        m.addAction("Çift sayfalar (2, 4, 6…)", lambda: self.select_where(lambda i, r: i % 2 == 1, "çift sayfalar"))
        m.addAction("Sayfa aralığı… (ör. 1-5, 8, 10-son)", self.select_range)
        m.addSeparator()
        m.addAction("Boş sayfalar (taramalardaki)", self.select_blank)
        m.addAction("Yatay sayfalar", lambda: self.select_where(
            lambda i, r: self.ws.page_size(r)[0] > self.ws.page_size(r)[1], "yatay sayfalar"))
        m.addAction("Dikey sayfalar", lambda: self.select_where(
            lambda i, r: self.ws.page_size(r)[0] <= self.ws.page_size(r)[1], "dikey sayfalar"))
        srcs = self.ws.visible_sources()
        if len(srcs) > 1:
            sub = m.addMenu("Şu dosyadan gelenler")
            for s in srcs:
                sub.addAction(QIcon(color_dot(s.color)), s.name,
                              lambda sid=s.id, n=s.name: self.select_where(lambda i, r: r.src == sid, n))

    def invert_selection(self):
        chosen = set(self.selected_uids())
        self.select_where(lambda i, r: r.uid not in chosen, "seçim tersine çevrildi")

    def select_range(self):
        rows = self._scope_rows()
        if len(rows) != 1:
            self.flash("Aralık seçmek için önce bir belgeye tıklayın.")
            return
        spec, ok = QInputDialog.getText(self, "Sayfa aralığı seç",
                                        f"'{rows[0].name}' içinde seçilecek sayfalar ({len(rows[0].pages)} sayfa)\n"
                                        "Örnek: 1-5, 8, 10-son   ·   tek   ·   çift")
        if not ok or not spec.strip():
            return
        from ..utils import parse_pages
        try:
            wanted = set(parse_pages(spec, len(rows[0].pages)))
        except ToolError as e:
            QMessageBox.warning(self, "Aralık hatası", str(e))
            return
        self.select_where(lambda i, r: i in wanted, spec.strip())

    def select_blank(self):
        from ..ops.pages import is_blank
        QApplication.setOverrideCursor(Qt.WaitCursor)
        cache: dict = {}
        try:
            def blank(i, ref):
                if ref.src is None:
                    return True
                key = (ref.src, ref.index)
                if key not in cache:
                    cache[key] = is_blank(self.ws.sources[ref.src].doc[ref.index], 0.5)
                return cache[key]
            self.select_where(blank, "boş sayfalar")
        finally:
            QApplication.restoreOverrideCursor()

    # ================================================================ son dosyalar
    def _remember_files(self, paths):
        recent = [p for p in settings.get("studio_recent") or [] if p not in {str(x) for x in paths}]
        settings.set("studio_recent", ([str(p) for p in paths] + recent)[:10])

    def _fill_recent(self):
        m = self.recent_menu
        m.clear()
        items = [p for p in settings.get("studio_recent") or [] if Path(p).exists()]
        if not items:
            a = m.addAction("Henüz dosya yok")
            a.setEnabled(False)
            return
        for p in items:
            m.addAction(f"{Path(p).name}   —   {Path(p).parent}", lambda p=p: self.add_files([p]))
        m.addSeparator()
        m.addAction("Listeyi temizle", lambda: settings.set("studio_recent", []))

    # ================================================================ kaydetme ayarları, yazdırma, yardım
    def edit_options(self):
        dlg = SaveOptionsDialog(self, self.ws.options)
        if dlg.exec():
            dlg.apply_to(self.ws.options)
            settings.set("studio_save_opts", self.ws.options.to_dict())
            self._update_opts_label()
            self.flash("Kaydetme ayarları güncellendi: " + self.ws.options.summary())

    def _update_opts_label(self):
        self.opts_lbl.setText(" Kaydetme: " + self.ws.options.summary())

    def print_row(self, uid: str | None = None):
        from PySide6.QtPrintSupport import QAbstractPrintDialog, QPrintDialog, QPrinter
        rows = [r for r in self.ws.rows if r.pages]
        if not rows:
            self.flash("Yazdırılacak sayfa yok.")
            return
        row = self.ws.row(uid) if uid else (self.ws.row(self.active_row) if self.active_row in self.rows
                                            and self.ws.row(self.active_row).pages else rows[0])
        doc = self.ws.build(row)
        printer = QPrinter(QPrinter.HighResolution)
        printer.setDocName(row.name)
        dlg = QPrintDialog(printer, self)
        dlg.setWindowTitle(f"Yazdır — {row.name} ({doc.page_count} sayfa)")
        dlg.setMinMax(1, doc.page_count)
        dlg.setOption(QAbstractPrintDialog.PrintPageRange, True)
        if dlg.exec():
            n = self.print_doc(doc, printer)
            if n:
                self.flash(f"'{row.name}' yazıcıya gönderildi ({n} sayfa).")
        doc.close()

    def print_doc(self, doc, printer) -> int:
        """Belge sayfalarını yazıcıya çizer; yatay sayfaları kâğıda göre otomatik döndürür."""
        first, last = printer.fromPage(), printer.toPage()
        if first == 0:
            first, last = 1, doc.page_count
        pages = list(range(first - 1, min(last, doc.page_count)))
        painter = QPainter()
        if not painter.begin(printer):
            QMessageBox.warning(self, "Yazdırılamadı", "Yazıcı başlatılamadı.")
            return 0
        prog = QProgressDialog("Yazdırılıyor…", "İptal", 0, len(pages), self)
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(300)
        res = printer.resolution()
        area = printer.pageLayout().paintRectPixels(res)
        dpi = min(300, res)
        done = 0
        for k, i in enumerate(pages):
            if prog.wasCanceled():
                break
            if k:
                printer.newPage()
            page = doc[i]
            z = dpi / 72
            img = pixmap_from_fitz(page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False))
            if (img.width() > img.height()) != (area.width() > area.height()):
                img = img.transformed(QTransform().rotate(90))
            s = min(area.width() / img.width(), area.height() / img.height())
            w, h = img.width() * s, img.height() * s
            painter.drawImage(QRectF((area.width() - w) / 2, (area.height() - h) / 2, w, h), img)
            done += 1
            prog.setValue(k + 1)
            QApplication.processEvents()
        painter.end()
        prog.close()
        return done

    def show_help(self):
        HelpDialog(self).exec()

    # ================================================================ pencere
    def autoscroll(self):
        if not self._scroll_timer.isActive():
            self._scroll_timer.start(30)

    def stop_autoscroll(self):
        self._scroll_timer.stop()

    def _autoscroll_tick(self):
        vp = self.scroll.viewport()
        pos = vp.mapFromGlobal(QCursor.pos())
        if not vp.rect().adjusted(-40, -60, 40, 60).contains(pos):
            self._scroll_timer.stop()
            return
        sb = self.scroll.verticalScrollBar()
        edge = 60
        if pos.y() < edge:
            sb.setValue(sb.value() - max(4, (edge - pos.y()) // 2))
        elif pos.y() > vp.height() - edge:
            sb.setValue(sb.value() + max(4, (pos.y() - vp.height() + edge) // 2))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        QTimer.singleShot(0, lambda: self.add_files(paths))

    def closeEvent(self, e):
        settings.set("studio_geometry", bytes(self.saveGeometry().toBase64()).decode("ascii"))
        self.save_session()
        self.thumbs.stop()
        self.ws.close()
        e.accept()
