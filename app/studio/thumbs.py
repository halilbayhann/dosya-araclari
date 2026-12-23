"""Küçük resimler arka planda, ayrı bir iş parçacığında çizilir; yalnızca ekranda görünenler istenir."""
from __future__ import annotations

import threading
from collections import OrderedDict

import pymupdf as fitz
from PySide6.QtCore import QObject, QThread, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap

CACHE_LIMIT = 900
QUEUE_LIMIT = 400


class _Renderer(QThread):
    ready = Signal(object, QImage)

    def __init__(self):
        super().__init__()
        self.cv = threading.Condition()
        self.queue: list = []
        self.pending: set = set()
        self.sources: dict[int, tuple] = {}
        self.docs: dict[int, fitz.Document] = {}
        self.stopping = False

    def add_source(self, sid: int, path: str, data: bytes | None):
        with self.cv:
            self.sources[sid] = (path, data)

    def request(self, key):
        with self.cv:
            if key in self.pending:
                try:  # zaten sırada: öne al
                    self.queue.remove(key)
                except ValueError:
                    return
            self.pending.add(key)
            self.queue.append(key)
            if len(self.queue) > QUEUE_LIMIT:
                for old in self.queue[:-QUEUE_LIMIT]:
                    self.pending.discard(old)
                del self.queue[:-QUEUE_LIMIT]
            self.cv.notify()

    def stop(self):
        with self.cv:
            self.stopping = True
            self.cv.notify()

    def _doc(self, sid: int) -> fitz.Document:
        if sid not in self.docs:
            path, data = self.sources[sid]
            self.docs[sid] = fitz.open("pdf", data) if data is not None else fitz.open(path)
        return self.docs[sid]

    def run(self):
        while True:
            with self.cv:
                while not self.queue and not self.stopping:
                    self.cv.wait()
                if self.stopping:
                    break
                key = self.queue.pop()  # en son istenen (ekranda görünen) önce
            sid, index, size = key
            try:
                page = self._doc(sid)[index]
                z = size / max(page.rect.width, page.rect.height)
                pix = page.get_pixmap(matrix=fitz.Matrix(z, z), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
            except Exception:
                img = QImage()
            with self.cv:
                self.pending.discard(key)
            self.ready.emit(key, img)
        for d in self.docs.values():
            d.close()


class ThumbService(QObject):
    updated = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache: OrderedDict = OrderedDict()
        self.renderer = _Renderer()
        self.renderer.ready.connect(self._on_ready)
        self.renderer.start()
        self._notify = QTimer(self)
        self._notify.setSingleShot(True)
        self._notify.timeout.connect(self.updated)

    def register(self, src):
        self.renderer.add_source(src.id, str(src.path), src.pdf_bytes)

    def get(self, sid: int, index: int, size: int) -> QPixmap | None:
        key = (sid, index, size)
        pm = self.cache.get(key)
        if pm is not None:
            self.cache.move_to_end(key)
            return pm
        self.renderer.request(key)
        return None

    def _on_ready(self, key, img: QImage):
        self.cache[key] = QPixmap.fromImage(img) if not img.isNull() else QPixmap()
        while len(self.cache) > CACHE_LIMIT:
            self.cache.popitem(last=False)
        if not self._notify.isActive():
            self._notify.start(40)

    def stop(self):
        self.renderer.stop()
        self.renderer.wait(3000)
