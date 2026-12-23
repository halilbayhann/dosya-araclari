"""50: İş akışları — birden çok aracı sıraya koyup tek seferde çalıştırma."""
from __future__ import annotations

import copy
import threading

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from ..core import TOOLS, run_workflow
from ..settings import settings
from . import icons
from .tool_page import OutputChooser, requirement_problem
from .widgets import FileList, OptionsForm, label, push, reveal

PRESETS = [
    {"name": "Taranmış belgeleri arşivle (OCR + sıkıştır)",
     "steps": [{"tool": "ocr_pdf", "options": {}}, {"tool": "compress_pdf", "options": {"mode": "medium"}}]},
    {"name": "Birleştir ve sıkıştır",
     "steps": [{"tool": "merge", "options": {}}, {"tool": "compress_pdf", "options": {"mode": "medium"}}]},
    {"name": "Fotoğraflardan küçük bir PDF yap",
     "steps": [{"tool": "images_to_pdf", "options": {"combine": True}},
               {"tool": "compress_pdf", "options": {"mode": "medium"}}]},
    {"name": "Fotoğrafları paylaşıma hazırla (küçült + konumu sil)",
     "steps": [{"tool": "resize_image", "options": {"mode": "preset", "preset": "email"}},
               {"tool": "strip_metadata", "options": {"mode": "all"}},
               {"tool": "compress_image", "options": {"mode": "medium"}}]},
    {"name": "Sayfa numarası ve 'TASLAK' filigranı",
     "steps": [{"tool": "page_numbers", "options": {"format": "Sayfa {n} / {t}"}},
               {"tool": "watermark", "options": {"text": "TASLAK"}}]},
    {"name": "Birleştir, sıkıştır, şifrele",
     "steps": [{"tool": "merge", "options": {}}, {"tool": "compress_pdf", "options": {"mode": "medium"}},
               {"tool": "encrypt", "options": {}}]},
]


class StepDialog(QDialog):
    def __init__(self, tool, values: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Adım ayarları — {tool.name}")
        self.resize(460, 600)
        lay = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.form = OptionsForm(tool.options)
        vals = tool.defaults()
        vals.update(values)
        self.form.set_values(vals)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.addWidget(self.form if tool.options else label("Bu adımın ayarı yok.", "Muted"))
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Tamam")
        bb.button(QDialogButtonBox.Cancel).setText("Vazgeç")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)


class FlowWorker(QThread):
    progress = Signal(float, str)
    log = Signal(str)
    done = Signal(object)

    def __init__(self, steps, files, out_dir):
        super().__init__()
        self.steps, self.files, self.out_dir = steps, files, out_dir
        self.cancel_event = threading.Event()

    def run(self):
        self.done.emit(run_workflow(self.steps, self.files, self.out_dir, self.progress.emit, self.log.emit,
                                    self.cancel_event))


class WorkflowPage(QWidget):
    back = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Page")
        self.current: dict = {"name": "Yeni iş akışı", "steps": []}
        self.worker: FlowWorker | None = None
        self.outputs = []
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 16)
        root.setSpacing(10)
        back = push("Tüm araçlar", "back", "accent")
        back.setObjectName("Link")
        back.clicked.connect(self.back)
        root.addWidget(back, 0, Qt.AlignLeft)
        root.addWidget(label("İş Akışları", "H1"))
        root.addWidget(label("Birkaç işlemi sıraya koyun; her adımın çıktısı bir sonrakine girdi olur. "
                             "Ara dosyalar otomatik silinir, yalnızca son sonuç kaydedilir.", "Muted", wrap=True))
        cols = QHBoxLayout()
        cols.setSpacing(12)

        # 1: kayıtlı akışlar
        p1 = QFrame()
        p1.setObjectName("Panel")
        l1 = QVBoxLayout(p1)
        l1.addWidget(label("Akışlar", "H2"))
        self.flow_list = QListWidget()
        self.flow_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.flow_list.setWordWrap(True)
        self.flow_list.currentRowChanged.connect(self._select_flow)
        l1.addWidget(self.flow_list, 1)
        r = QHBoxLayout()
        nb = push("Yeni", "plus")
        nb.clicked.connect(self.new_flow)
        db = QPushButton("Sil")
        db.clicked.connect(self.delete_flow)
        r.addWidget(nb)
        r.addWidget(db)
        l1.addLayout(r)
        p1.setFixedWidth(270)
        cols.addWidget(p1)

        # 2: adımlar
        p2 = QFrame()
        p2.setObjectName("Panel")
        l2 = QVBoxLayout(p2)
        l2.addWidget(label("Adımlar", "H2"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("İş akışının adı")
        l2.addWidget(self.name_edit)
        self.step_list = QListWidget()
        self.step_list.itemDoubleClicked.connect(lambda *_: self.edit_step())
        l2.addWidget(self.step_list, 1)
        add_row = QHBoxLayout()
        self.tool_combo = QComboBox()
        for t in sorted((t for t in TOOLS.values() if not t.custom and t.run and not t.no_files), key=lambda t: t.number):
            self.tool_combo.addItem(icons.tool_icon(t), t.name, t.id)
        add_row.addWidget(self.tool_combo, 1)
        ab = QPushButton("Adım ekle")
        ab.clicked.connect(self.add_step)
        add_row.addWidget(ab)
        l2.addLayout(add_row)
        br = QHBoxLayout()
        for text, ic, fn in (("Ayarlar", "settings", self.edit_step), ("", "up", lambda: self.move_step(-1)),
                             ("", "down", lambda: self.move_step(1)), ("Kaldır", "trash", self.remove_step)):
            b = push(text, ic)
            b.clicked.connect(fn)
            br.addWidget(b)
        br.addStretch(1)
        sb = push("Akışı kaydet", "save")
        sb.clicked.connect(self.save_flow)
        br.addWidget(sb)
        l2.addLayout(br)
        cols.addWidget(p2, 3)

        # 3: dosyalar ve çalıştırma
        p3 = QFrame()
        p3.setObjectName("Panel")
        l3 = QVBoxLayout(p3)
        hr = QHBoxLayout()
        hr.addWidget(label("Dosyalar", "H2"))
        hr.addStretch(1)
        af = push("Dosya ekle", "plus")
        af.clicked.connect(self.add_files)
        hr.addWidget(af)
        cl = QPushButton("Temizle")
        hr.addWidget(cl)
        l3.addLayout(hr)
        self.files = FileList()
        cl.clicked.connect(self.files.clear_all)
        l3.addWidget(self.files, 1)
        l3.addWidget(label("Kayıt yeri", "OptLabel"))
        self.out_choice = OutputChooser()
        l3.addWidget(self.out_choice)
        self.run_btn = push("İş akışını çalıştır", "zap", primary=True)
        self.run_btn.clicked.connect(self.run_flow)
        l3.addWidget(self.run_btn)
        prow = QHBoxLayout()
        self.status = label("", None, wrap=True)
        prow.addWidget(self.status, 1)
        self.cancel_btn = QPushButton("İptal")
        self.cancel_btn.clicked.connect(lambda: self.worker and self.worker.cancel_event.set())
        self.cancel_btn.hide()
        prow.addWidget(self.cancel_btn)
        self.show_btn = push("Göster", "folder_open")
        self.show_btn.clicked.connect(lambda: self.outputs and reveal(self.outputs[0]))
        self.show_btn.hide()
        prow.addWidget(self.show_btn)
        l3.addLayout(prow)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        l3.addWidget(self.bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(140)
        l3.addWidget(self.log)
        cols.addWidget(p3, 3)
        root.addLayout(cols, 1)
        self._reload_flows()

    # ---------------------------------------------------------------- akış listesi
    def _all_flows(self):
        return [dict(f, preset=True) for f in PRESETS] + [dict(f, preset=False) for f in settings.get("workflows")]

    def _reload_flows(self, select_name: str | None = None):
        self.flows = self._all_flows()
        self.flow_list.blockSignals(True)
        self.flow_list.clear()
        for f in self.flows:
            self.flow_list.addItem(QListWidgetItem(("★ " if f["preset"] else "• ") + f["name"]))
        self.flow_list.blockSignals(False)
        idx = next((i for i, f in enumerate(self.flows) if f["name"] == select_name), 0)
        self.flow_list.setCurrentRow(idx)
        self._select_flow(idx)

    def _select_flow(self, row):
        if 0 <= row < len(self.flows):
            self.current = copy.deepcopy({"name": self.flows[row]["name"], "steps": self.flows[row]["steps"]})
            self.name_edit.setText(self.current["name"])
            self._render_steps()

    def _render_steps(self):
        self.step_list.clear()
        for i, s in enumerate(self.current["steps"]):
            t = TOOLS.get(s["tool"])
            if not t:
                continue
            changed = [o.label for o in t.options if o.key in s.get("options", {}) and s["options"][o.key] != o.default]
            extra = f"   ({', '.join(changed[:3])}{'…' if len(changed) > 3 else ''} ayarlı)" if changed else ""
            self.step_list.addItem(QListWidgetItem(icons.tool_icon(t), f"{i + 1}.  {t.name}{extra}"))

    def new_flow(self):
        self.current = {"name": "Yeni iş akışı", "steps": []}
        self.flow_list.clearSelection()
        self.name_edit.setText(self.current["name"])
        self.name_edit.selectAll()
        self.name_edit.setFocus()
        self._render_steps()

    def save_flow(self):
        name = self.name_edit.text().strip() or "İş akışı"
        if not self.current["steps"]:
            QMessageBox.information(self, "Adım yok", "Önce en az bir adım ekleyin.")
            return
        if any(p["name"] == name for p in PRESETS):
            name += " (kopya)"
        flows = [f for f in settings.get("workflows") if f["name"] != name]
        steps = [{"tool": s["tool"], "options": {k: v for k, v in s.get("options", {}).items()
                                                 if not any(o.key == k and o.kind == "password"
                                                            for o in TOOLS[s["tool"]].options)}}
                 for s in self.current["steps"]]
        flows.append({"name": name, "steps": steps})
        settings.set("workflows", flows)
        self._reload_flows(name)
        self.status.setText("✔ İş akışı kaydedildi. (Şifreler güvenlik için kaydedilmez.)")

    def delete_flow(self):
        row = self.flow_list.currentRow()
        if not (0 <= row < len(self.flows)):
            return
        f = self.flows[row]
        if f["preset"]:
            QMessageBox.information(self, "Hazır akış", "Hazır akışlar silinemez; kopyalayıp değiştirebilirsiniz.")
            return
        settings.set("workflows", [x for x in settings.get("workflows") if x["name"] != f["name"]])
        self._reload_flows()

    # ---------------------------------------------------------------- adımlar
    def add_step(self):
        tid = self.tool_combo.currentData()
        self.current["steps"].append({"tool": tid, "options": {}})
        self._render_steps()
        self.step_list.setCurrentRow(len(self.current["steps"]) - 1)

    def edit_step(self):
        row = self.step_list.currentRow()
        if row < 0:
            return
        step = self.current["steps"][row]
        tool = TOOLS[step["tool"]]
        dlg = StepDialog(tool, step.get("options", {}), self)
        if dlg.exec():
            step["options"] = dlg.form.values()
            self._render_steps()
            self.step_list.setCurrentRow(row)

    def move_step(self, d):
        row = self.step_list.currentRow()
        steps = self.current["steps"]
        if row < 0 or not (0 <= row + d < len(steps)):
            return
        steps[row], steps[row + d] = steps[row + d], steps[row]
        self._render_steps()
        self.step_list.setCurrentRow(row + d)

    def remove_step(self):
        row = self.step_list.currentRow()
        if row >= 0:
            del self.current["steps"][row]
            self._render_steps()

    # ---------------------------------------------------------------- çalıştırma
    def add_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Dosya seçin")
        if files:
            self.files.add_paths(files)

    def load_files(self, paths):
        self.files.add_paths(paths)

    def run_flow(self):
        steps = self.current["steps"]
        files = self.files.paths()
        if not steps:
            QMessageBox.information(self, "Adım yok", "Önce iş akışına adım ekleyin.")
            return
        if not files:
            QMessageBox.information(self, "Dosya yok", "Önce dosya ekleyin.")
            return
        for s in steps:
            prob = requirement_problem(TOOLS[s["tool"]])
            if prob:
                QMessageBox.warning(self, "Eksik bileşen", f"{TOOLS[s['tool']].name}: {prob}")
                return
        first = TOOLS[steps[0]["tool"]]
        if not any(first.accepts(f) for f in files):
            QMessageBox.information(self, "Uygun dosya yok", f"İlk adım ({first.name}) bu dosyaları kabul etmiyor.")
            return
        self.worker = FlowWorker(copy.deepcopy(steps), files, self.out_choice.out_dir())
        self.worker.progress.connect(lambda f, t: (self.bar.setValue(int(f * 1000)), t and self.status.setText(t)))
        self.worker.log.connect(self.log.appendPlainText)
        self.worker.done.connect(self._done)
        self.log.clear()
        self.bar.setValue(0)
        self.run_btn.setEnabled(False)
        self.cancel_btn.show()
        self.show_btn.hide()
        self.worker.start()

    def _done(self, res):
        self.run_btn.setEnabled(True)
        self.cancel_btn.hide()
        self.outputs = [p for p in res.outputs if p.exists()]
        self.worker = None
        if res.cancelled:
            self.status.setText("■ İptal edildi.")
        elif self.outputs:
            self.bar.setValue(1000)
            self.status.setText(f"✔ Tamamlandı: {len(self.outputs)} dosya" +
                                (f" ({len(res.errors)} hata)" if res.errors else ""))
            self.show_btn.show()
        else:
            self.status.setText("✖ İş akışı tamamlanamadı: " + (res.errors[0][1] if res.errors else "çıktı yok"))
