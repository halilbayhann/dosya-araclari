"""Dosya Araçları girişi: tek örnek (sağ tıktan gelen çoklu dosyalar tek pencerede toplanır)."""
from __future__ import annotations

import argparse

from . import APP_ID, APP_NAME
from .single import forward_if_running, instance_name, listen, make_app


def run(argv: list[str]) -> int:
    if argv[:1] == ["--studio"]:  # paketlenmiş exe'de PDF Sayfa Düzenleyici aynı exe'nin bu kipidir
        from .studio.main import run as studio_run
        return studio_run(argv[1:])
    if argv[:1] == ["--selftest"] and len(argv) >= 2:  # gizli doğrulama komutu (paketlenmiş exe'yi sınamak için)
        from .selftest import run_selftest
        return run_selftest(argv[1])
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--tool")
    ap.add_argument("files", nargs="*")
    args, _ = ap.parse_known_args(argv)

    app = make_app(APP_NAME, f"{APP_ID}.App")
    name = instance_name(APP_ID)
    if forward_if_running(name, {"tool": args.tool, "files": args.files}):
        return 0

    from .ops import load_all
    from .settings import settings

    load_all()  # tüm araçları kaydet
    from .ui import theme
    from .ui.main_window import MainWindow

    theme.apply(app, settings.get("theme"))
    win = MainWindow()
    server = listen(name, lambda msg: win.queue_request(msg.get("tool"), msg.get("files") or []))  # noqa: F841
    win.show()
    if args.tool or args.files:
        win.queue_request(args.tool, args.files)
    return app.exec()
