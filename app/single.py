"""İki programın ortak başlangıç altyapısı: tek örnek, mesajlaşma, hata yakalama."""
from __future__ import annotations

import ctypes
import getpass
import json
import sys
import time
import traceback
from datetime import datetime

from PySide6.QtCore import QLibraryInfo, QLocale, Qt, QTranslator
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMessageBox

from .paths import data_dir


def make_app(title: str, model_id: str) -> QApplication:
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(title)
    # Qt'nin kendi düğme/pencere metinleri (Evet/Hayır, Tamam/İptal…) Türkçe olsun
    QLocale.setDefault(QLocale(QLocale.Turkish, QLocale.Turkey))
    tr = QTranslator(app)
    if tr.load("qtbase_tr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)

    def hook(etype, value, tb):
        try:
            with open(data_dir() / "hata_kaydi.log", "a", encoding="utf-8") as fh:
                fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {title}: yakalanmamış hata\n"
                         + "".join(traceback.format_exception(etype, value, tb)))
        except OSError:
            pass
        QMessageBox.critical(None, title, f"Beklenmeyen bir hata oluştu:\n{value}\n\nAyrıntılar hata kaydına yazıldı.")

    sys.excepthook = hook
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(model_id)
    except Exception:
        pass
    return app


def instance_name(key: str) -> str:
    return f"{key}-{getpass.getuser()}"


def forward_if_running(name: str, payload: dict, wait_s: float = 6.0) -> bool:
    """Program zaten açıksa isteği ona iletir ve True döner (bu örnek kapanmalı)."""
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW(None, False, "Local\\" + name)
    if kernel32.GetLastError() != 183:  # ERROR_ALREADY_EXISTS değil: ilk örnek biziz
        return False
    deadline = time.time() + wait_s
    while time.time() < deadline:
        sock = QLocalSocket()
        sock.connectToServer(name)
        if sock.waitForConnected(300):
            sock.write((json.dumps(payload) + "\n").encode("utf-8"))
            sock.waitForBytesWritten(2000)
            sock.disconnectFromServer()
            return True
        time.sleep(0.15)
    return False


def listen(name: str, on_message) -> QLocalServer:
    server = QLocalServer()
    QLocalServer.removeServer(name)
    server.listen(name)

    def on_conn():
        sock = server.nextPendingConnection()
        buf = bytearray()

        def read():
            buf.extend(bytes(sock.readAll()))
            while b"\n" in buf:
                line, _, rest = bytes(buf).partition(b"\n")
                buf[:] = rest
                try:
                    on_message(json.loads(line.decode("utf-8")))
                except ValueError:
                    pass

        sock.readyRead.connect(read)
        sock.disconnected.connect(sock.deleteLater)

    server.newConnection.connect(on_conn)
    return server
