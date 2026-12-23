"""PDF Sayfa Düzenleyici girişi: tek örnek; sağ tıktan gelen dosyalar açık pencereye eklenir."""
from __future__ import annotations

from .. import VERSION
from ..single import forward_if_running, instance_name, listen, make_app
from . import STUDIO_ID, STUDIO_NAME


def selftest(out_dir: str, files: list[str]) -> int:
    """Gizli doğrulama komutu (paketlenmiş exe'yi test etmek için): pencere açmadan dosyaları yükler,
    kaydetme ayarlarını ve kâğıt başına 2 sayfayı uygulayıp kaydeder, sonucu selftest.json'a yazar."""
    import json
    import traceback
    from pathlib import Path
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    report: dict = {"ok": False}
    try:
        import pymupdf as fitz
        from .model import Workspace
        ws = Workspace()
        _, errors = ws.add_files(files)
        ws.options.compress, ws.options.paper, ws.options.numbers = "medium", "A4", "bc_total"
        if ws.rows:
            ws.rows[0].nup = 2
            ws.rotate([ws.rows[0].pages[0].uid], 90)
        saved = ws.save_all(out)
        from PySide6.QtCore import QLibraryInfo
        qt_tr = (Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath)) / "qtbase_tr.qm").exists()
        # arayüz: pencere gösterilmeden kurulur; çizgi ikonların paketlenmiş exe'de de çizildiği doğrulanır
        from PySide6.QtWidgets import QApplication, QPushButton
        from ..ui import icons, theme
        from .window import StudioWindow
        app = QApplication.instance() or make_app(STUDIO_NAME, STUDIO_ID)
        theme.apply(app, "light")
        img = icons.pixmap("save", "#000000", 24).toImage()
        drawn = any(img.pixelColor(x, y).alpha() > 0 for x in range(img.width()) for y in range(img.height()))
        win = StudioWindow()
        with_icons = sum(1 for b in win.findChildren(QPushButton) if not b.icon().isNull())
        win.thumbs.stop()
        win.ws.close()
        ui_ok = drawn and with_icons >= 20
        report.update(errors=errors, saved=[{"name": p.name, "pages": fitz.open(p).page_count} for p in saved],
                      qt_turkce=qt_tr, arayuz={"ikon_cizildi": drawn, "ikonlu_dugme": with_icons},
                      surum=VERSION, ok=bool(saved) and not errors and qt_tr and ui_ok)
    except Exception:
        report["error"] = traceback.format_exc()
    (out / "selftest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1


def run(argv: list[str]) -> int:
    if argv[:1] == ["--selftest"] and len(argv) >= 2:
        return selftest(argv[1], argv[2:])
    files = [a for a in argv if not a.startswith("--")]
    app = make_app(STUDIO_NAME, STUDIO_ID)
    name = instance_name(STUDIO_ID)
    if forward_if_running(name, {"files": files}):
        return 0

    from ..settings import settings
    from ..ui import theme
    from .window import StudioWindow

    theme.apply(app, settings.get("theme"))
    win = StudioWindow()
    server = listen(name, lambda msg: win.queue_files(msg.get("files") or []))  # noqa: F841
    win.show()
    win.restore_session()
    if files:
        win.queue_files(files)
    return app.exec()
