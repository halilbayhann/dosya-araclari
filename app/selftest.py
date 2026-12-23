"""Gizli doğrulama komutu: programın (özellikle paketlenmiş exe'nin) eksiksiz çalıştığını pencere göstermeden sınar.

Kullanım:  "Dosya Araçları.exe" --selftest <çıktı_klasörü>      →  <çıktı_klasörü>\\selftest.json   ("ok": true olmalı)
Kaynaktan: .venv\\Scripts\\python.exe main.py --selftest <çıktı_klasörü>

Kendi örnek dosyalarını üretir, başlıca araçları birer kez çalıştırır, bütün araç ekranlarını kurar.
Gerçek ayarlara dokunmaz: ayar klasörü çıktı klasörünün içine yönlendirilir. Masaüstüne, kayıt defterine yazmaz.
"""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
import zipfile
from pathlib import Path

UDF = ('<?xml version="1.0" encoding="UTF-8"?><template format_id="1.8"><content><![CDATA[{text}]]></content>'
       '<properties><pageFormat mediaSizeName="1" leftMargin="70.87" rightMargin="70.87" topMargin="70.87" '
       'bottomMargin="70.87" paperOrientation="1"/></properties><elements resolver="hvl-default">'
       '<paragraph Alignment="1"><content startOffset="0" length="{n1}" bold="true" size="14"/></paragraph>'
       '<paragraph><content startOffset="{n1}" length="{n2}"/></paragraph></elements>'
       '<styles><style name="hvl-default" family="Times New Roman" size="12"/></styles></template>')


def run_selftest(out_dir: str) -> int:
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    (out / "ayar").mkdir(exist_ok=True)
    os.environ["APPDATA"] = str(out / "ayar")  # ayarlar içe aktarılmadan önce: gerçek ayar klasörüne dokunulmaz
    import faulthandler
    guard = open(out / "takildi.txt", "w", encoding="utf-8")
    faulthandler.dump_traceback_later(420, exit=True, file=guard)  # bir pencerede takılırsa sonsuza dek beklemesin

    from . import VERSION
    report: dict = {"ok": False, "surum": VERSION, "paketli": bool(getattr(sys, "frozen", False))}
    try:
        _run(out, report)
    except Exception:
        report["hata"] = traceback.format_exc()
    faulthandler.cancel_dump_traceback_later()
    guard.close()
    try:
        (out / "takildi.txt").unlink()
    except OSError:
        pass
    (out / "selftest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if report["ok"] else 1


def _run(out: Path, report: dict):
    from . import APP_ID, APP_NAME
    from .single import make_app
    app = make_app(APP_NAME, f"{APP_ID}.Selftest")
    slot_errors: list[str] = []
    sys.excepthook = lambda et, v, tb: slot_errors.append("".join(traceback.format_exception(et, v, tb)))

    import pymupdf as fitz
    from PIL import Image, ImageDraw

    from . import core, office, scanner, shell
    from .core import TOOLS, Job, execute
    from .ops import load_all, ocr, utility, webprint
    from .paths import font_file, tessdata_dir

    load_all()
    clock = time.time()
    phases: dict[str, float] = {}

    def phase(name: str):
        nonlocal clock
        phases[name] = round(time.time() - clock, 1)
        clock = time.time()

    unexpected: list[str] = []
    core.log_exception = lambda ctx: unexpected.append(f"{ctx}\n{traceback.format_exc()}")
    report["arac_sayisi"] = len(TOOLS)

    # ------------------------------------------------------------ örnek dosyalar
    g = out / "girdi ığüşöç"  # Türkçe harfli klasör: gerçek kullanımdaki dosya yolları gibi
    g.mkdir(exist_ok=True)

    def make_pdf(path: Path, pages: int) -> Path:
        d = fitz.open()
        for i in range(pages):
            pg = d.new_page()
            pg.insert_font(fontname="F0", fontfile=str(font_file("arial")))
            pg.insert_text((72, 90), f"Örnek Belge — Sayfa {i + 1}", fontsize=20, fontname="F0")
            for k in range(10):
                pg.insert_text((72, 140 + k * 24), "Şube müdürlüğü görüşü olumludur. İğne, çiçek, ölçü: 1.250,00 TL.",
                               fontsize=12, fontname="F0")
            pg.draw_rect(fitz.Rect(72, 420, 520, 520), color=(0.2, 0.4, 0.8), width=1.5)
        d.save(str(path))
        d.close()
        return path

    pdf, pdf2 = make_pdf(g / "belge.pdf", 4), make_pdf(g / "ikinci.pdf", 2)
    d = fitz.open(str(pdf))
    pix = d[0].get_pixmap(dpi=200)
    d.close()
    scan = g / "tarama.pdf"  # yazısı resim olan PDF (OCR için)
    d = fitz.open()
    pg = d.new_page(width=595, height=842)
    pg.insert_image(pg.rect, pixmap=pix)
    d.save(str(scan))
    d.close()
    img = Image.new("RGB", (1200, 800), (245, 245, 240))
    c = ImageDraw.Draw(img)
    c.rectangle([100, 100, 1100, 700], outline=(20, 60, 140), width=6)
    c.rectangle([160, 200, 500, 420], fill=(200, 30, 30))
    png = g / "resim.png"
    img.save(png)
    import numpy as np
    yy, xx = np.mgrid[0:2000, 0:3000]
    noise = np.random.default_rng(7).integers(0, 40, (2000, 3000))
    photo = np.dstack([(xx / 12 + noise) % 256, (yy / 8 + noise) % 256, ((xx + yy) / 20 + noise) % 256]).astype("uint8")
    jpg = g / "foto.jpg"  # büyük "fotoğraf": Office sıkıştırmanın küçültebileceği bir resim
    Image.fromarray(photo).save(jpg, quality=95)
    txt = g / "metin.txt"
    txt.write_text("Türkçe deneme metni: ğüşıöç İĞÜŞÖÇ\nİkinci satır.\n" * 10, encoding="utf-8")
    html = g / "sayfa.html"
    html.write_text("<html><meta charset='utf-8'><body><h1>Başlık</h1><p>Deneme: ğüşıöç</p></body></html>", encoding="utf-8")
    import docx
    docx_path = g / "yazi.docx"
    w = docx.Document()
    w.add_heading("Deneme Belgesi", 1)
    w.add_paragraph("Şube müdürlüğü görüşü olumludur. İğne, çiçek, ölçü.")
    w.add_picture(str(jpg), width=docx.shared.Cm(8))
    w.save(str(docx_path))
    udf = g / "belge.udf"
    t1, t2 = "DURUŞMA TUTANAĞI\n", "Dilekçemizi tekrar ederiz; öğrenci, çiçek, ığdır, şüphe.\n"
    with zipfile.ZipFile(udf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("content.xml", UDF.format(text=t1 + t2, n1=len(t1), n2=len(t2)))

    phase("ornekler")
    # ------------------------------------------------------------ araçlar
    qr_text = "Dosya Araçları deneme ğüşıöç 2.0"
    plan = [
        ("merge", [pdf, pdf2, png], {}), ("split", [pdf], {"mode": "every", "every": 2}), ("rotate", [pdf], {}),
        ("nup", [pdf], {}), ("compress_pdf", [pdf], {}), ("grayscale_pdf", [pdf], {}),
        ("images_to_pdf", [png], {}), ("text_to_pdf", [txt], {}),
        ("pdf_to_word", [pdf], {}), ("pdf_to_excel", [pdf], {}), ("pdf_to_ppt", [pdf], {}),
        ("pdf_to_images", [pdf], {}), ("pdf_to_text", [pdf], {}),
        ("ocr_pdf", [scan], {}), ("ocr_text", [scan], {}),
        ("page_numbers", [pdf], {}), ("watermark", [pdf], {}), ("header_footer", [pdf], {"header_center": "Deneme"}),
        ("redact", [pdf], {"terms": "müdürlüğü"}), ("metadata", [pdf], {"title": "Deneme"}),
        ("encrypt", [pdf], {"user_pw": "Deneme123", "user_pw2": "Deneme123"}), ("repair", [pdf], {}),
        ("compare", [pdf, pdf2], {}), ("pdfa", [pdf], {}),
        ("image_convert", [png], {}), ("compress_image", [png], {}), ("resize_image", [png], {}),
        ("strip_metadata", [png], {}), ("compress_office", [docx_path], {}),
        ("qr_create", [], {"kind": "text", "text": qr_text}), ("barcode_create", [], {"text": "DENEME-123"}),
        ("udf_convert", [udf], {"format": "both", "engine": "builtin"}),
    ]
    skipped = []
    if office.is_installed("word"):
        plan.append(("word_to_pdf", [docx_path], {}))
    else:
        skipped.append("word_to_pdf (Microsoft Word kurulu değil)")
    if webprint.find_browser():
        plan.append(("html_to_pdf", [html], {}))
    else:
        skipped.append("html_to_pdf (Edge/Chrome bulunamadı)")

    tools: dict = {}
    outputs: dict[str, list[Path]] = {}
    for tid, files, opts in plan:
        tool = TOOLS[tid]
        target = out / "cikti" / tid
        target.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        res = execute(Job(tool, files, dict(tool.defaults(), **opts), out_dir=target))
        made = [Path(o) for o in res.outputs if Path(o).exists()]
        outputs[tid] = made
        entry = {"ok": bool(made) and not res.errors, "cikti": len(made), "sure": round(time.time() - t0, 1)}
        if res.errors:
            entry["hata"] = [m for _f, m in res.errors]
        tools[tid] = entry
    report["araclar"] = tools
    report["atlanan"] = skipped

    ocr_text = ""
    if outputs.get("ocr_pdf"):
        d = fitz.open(str(outputs["ocr_pdf"][0]))
        ocr_text = d[0].get_text()
        d.close()
    report["ocr"] = {"dil_dosyalari": ocr.available() and sorted(p.stem for p in tessdata_dir().glob("*.traineddata")),
                     "yazi_okundu": "Belge" in ocr_text and "Sayfa" in ocr_text}
    # Dil dosyalarının yolunda Türkçe harf varsa (paketlenmiş klasör adı böyledir) iki çözüm yolu da denenir
    td = str(tessdata_dir()) if ocr.available() else ""
    report["ocr"]["yol_ascii"] = td.isascii()
    report["ocr"]["kullanilan_yol"] = ("doğrudan" if td.isascii() else
                                       "kısa yol" if ocr.tess_dir(td)[1] is None else "klasöre geçerek")
    keep_short, cwd_before = ocr._short_path, os.getcwd()
    ocr._short_path = lambda path: None  # kısa ad üretmeyen disk taklidi
    try:
        d = fitz.open(str(scan))
        try:
            fallback_text = ocr.page_text(d[0], "tur+eng", 150)
        finally:
            d.close()
    except Exception:
        fallback_text = ""
        unexpected.append("ocr (klasöre geçerek)\n" + traceback.format_exc())
    finally:
        ocr._short_path = keep_short
    report["ocr"]["kisa_yol_yokken_okundu"] = "Belge" in fallback_text and "Sayfa" in fallback_text
    report["ocr"]["calisma_klasoru_geri_dondu"] = os.getcwd() == cwd_before
    qr_ok = False
    if outputs.get("qr_create"):
        qr_ok = any(text == qr_text for _kind, text in utility.read_codes(Image.open(outputs["qr_create"][0])))
    report["qr_geri_okundu"] = qr_ok
    try:
        report["tarayici"] = f"{len(scanner.list_scanners())} aygıt"
        scanner_ok = True
    except scanner.ScanError as e:  # hizmet kapalı olabilir: program hatası değil
        report["tarayici"] = f"hizmet kullanılamıyor: {e}"
        scanner_ok = True
    except Exception:
        report["tarayici"] = traceback.format_exc()
        scanner_ok = False
    report["sayfa_duzenleyici_komutu"] = shell.launch_command("organize")
    phase("araclar")

    # ------------------------------------------------------------ arayüz (pencere gösterilmez)
    from PySide6.QtCore import QCoreApplication, QEvent, QLibraryInfo

    from .ui import icons, signature, theme
    from .ui.main_window import MainWindow

    signature.SignatureDialog.exec = lambda self: 0  # kipli pencere bekletmesin
    theme.apply(app, "light")
    im = icons.pixmap("save", "#000000", 24).toImage()
    drawn = any(im.pixelColor(x, y).alpha() > 0 for x in range(im.width()) for y in range(im.height()))
    win = MainWindow()

    def pump():
        for _ in range(5):
            app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)

    opened, failed = 0, []
    for tool in sorted(TOOLS.values(), key=lambda t: t.number):
        if tool.custom == "organize":  # ayrı kip/program başlatır; burada açılmaz
            continue
        win.stack.setCurrentWidget(win.home)
        win.open_tool(tool.id, [])
        pump()
        if win.stack.currentWidget() is win.home:
            failed.append(tool.id)
        else:
            opened += 1
    win._apply_theme("dark")
    pump()
    win._apply_theme("light")
    pump()
    for p in win.custom_pages.values():
        p.dirty = False
    win.close()
    pump()
    phase("arayuz")
    report["sureler"] = phases
    qt_tr = (Path(QLibraryInfo.path(QLibraryInfo.TranslationsPath)) / "qtbase_tr.qm").exists()
    report["arayuz"] = {"acilan_ekran": opened, "acilmayan": failed, "ikon_cizildi": drawn}
    report["qt_turkce"] = qt_tr
    report["beklenmeyen_hata"] = unexpected + slot_errors
    report["ok"] = (all(t["ok"] for t in tools.values()) and not unexpected and not slot_errors and not failed
                    and opened == len(TOOLS) - 1 and drawn and qt_tr and report["ocr"]["yazi_okundu"] and qr_ok
                    and report["ocr"]["kisa_yol_yokken_okundu"] and report["ocr"]["calisma_klasoru_geri_dondu"]
                    and scanner_ok)
