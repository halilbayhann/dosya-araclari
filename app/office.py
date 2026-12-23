"""Microsoft Office (Word/Excel/PowerPoint) otomasyonu.

Kullanıcının zaten açık olan Office penceresine dokunulmaz: Office önceden açık belge
içeriyorsa program yalnızca kendi açtığı dosyayı kapatır, uygulamayı kapatmaz.
"""
from __future__ import annotations

import subprocess
import winreg
from pathlib import Path

from .core import ToolError

PROGIDS = {"word": "Word.Application", "excel": "Excel.Application", "powerpoint": "PowerPoint.Application"}
NAMES = {"word": "Microsoft Word", "excel": "Microsoft Excel", "powerpoint": "Microsoft PowerPoint"}
_DUMMY_PW = "\u0001dosyaaraclari"  # şifre penceresi açılmasın diye; şifresiz dosyada yok sayılır


def is_installed(kind: str) -> bool:
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, PROGIDS[kind] + "\\CLSID"))
        return True
    except OSError:
        return False


def any_installed() -> bool:
    return any(is_installed(k) for k in PROGIDS)


EXES = {"word": "WINWORD.EXE", "excel": "EXCEL.EXE", "powerpoint": "POWERPNT.EXE"}


def _pids(exe: str) -> set[int]:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {exe}", "/FO", "CSV", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids = set()
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def kill_pid(pid: int):
    subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class OfficeApp:
    """with OfficeApp('word') as app: ..."""

    def __init__(self, kind: str):
        self.kind = kind
        self.app = None
        self.owned = False
        self.pid: int | None = None

    def __enter__(self):
        if not is_installed(self.kind):
            raise ToolError(f"Bu işlem için {NAMES[self.kind]} gerekli, ancak bilgisayarda bulunamadı.")
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        before = _pids(EXES[self.kind])
        self.app = win32com.client.DispatchEx(PROGIDS[self.kind])
        new = _pids(EXES[self.kind]) - before
        app = self.app
        if self.kind == "word":
            self.owned = app.Documents.Count == 0
        elif self.kind == "excel":
            self.owned = app.Workbooks.Count == 0
        else:
            self.owned = app.Presentations.Count == 0
        if self.owned and len(new) == 1:
            self.pid = new.pop()  # yalnızca programın kendi başlattığı Office işlemi
        if self.owned:
            try:
                if self.kind != "powerpoint":
                    app.Visible = False
                app.DisplayAlerts = 0 if self.kind != "excel" else False
                app.AutomationSecurity = 3  # makroları devre dışı bırak
                if self.kind == "excel":
                    app.ScreenUpdating = False
                    app.EnableEvents = False
                    app.AskToUpdateLinks = False
            except Exception:
                pass
        return app

    def __exit__(self, *exc):
        import pythoncom
        try:
            if self.app is not None and self.owned:
                self.app.Quit()
        except Exception:
            pass
        self.app = None
        pythoncom.CoUninitialize()
        return False


def _app(job, kind):
    key = "office_" + kind
    fresh = key not in job._resources
    app = job.resource(key, lambda: OfficeApp(kind))
    cm = job._resources[key][0]
    if fresh and cm.pid:
        job.add_cancel_hook(lambda pid=cm.pid: kill_pid(pid))
    return app


# ------------------------------------------------------------------ Word
def open_word(app, src: Path, read_only=True):
    return app.Documents.Open(str(src), ConfirmConversions=False, ReadOnly=read_only,
                              AddToRecentFiles=False, PasswordDocument=_DUMMY_PW,
                              Visible=False, NoEncodingDialog=True)


def word_to_pdf(job, src: Path, dst: Path, quality: str = "print", bookmarks: bool = True,
                markup: bool = False, pdfa: bool = False):
    app = _app(job, "word")
    try:
        doc = open_word(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        doc.ExportAsFixedFormat(OutputFileName=str(dst), ExportFormat=17, OpenAfterExport=False,
                                OptimizeFor=0 if quality == "print" else 1, Range=0,
                                Item=7 if markup else 0, IncludeDocProps=True, KeepIRM=True,
                                CreateBookmarks=1 if bookmarks else 0, DocStructureTags=True,
                                BitmapMissingFonts=True, UseISO19005_1=pdfa)
    finally:
        doc.Close(SaveChanges=0)


def word_save_as(job, src: Path, dst: Path, fmt: int):
    app = _app(job, "word")
    try:
        doc = open_word(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        doc.SaveAs2(str(dst), FileFormat=fmt, AddToRecentFiles=False)
    finally:
        doc.Close(SaveChanges=0)


# ------------------------------------------------------------------ Excel
def open_excel(app, src: Path):
    return app.Workbooks.Open(str(src), UpdateLinks=0, ReadOnly=True, Password=_DUMMY_PW,
                              IgnoreReadOnlyRecommended=True, AddToMru=False, Notify=False)


def excel_to_pdf(job, src: Path, dst: Path, scope: str = "all", fit: str = "none",
                 orientation: str = "auto", paper: str = "keep", gridlines: bool = False,
                 ignore_print_areas: bool = False, quality: str = "print"):
    app = _app(job, "excel")
    try:
        wb = open_excel(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        sheets = [wb.ActiveSheet] if scope == "active" else [ws for ws in wb.Worksheets if ws.Visible == -1]
        if fit != "none" or orientation != "auto" or paper != "keep" or gridlines:
            try:
                app.PrintCommunication = False
            except Exception:
                pass
            for ws in sheets:
                try:
                    ps = ws.PageSetup
                except Exception:
                    continue
                if fit in ("width", "page"):
                    ps.Zoom = False
                    ps.FitToPagesWide = 1
                    ps.FitToPagesTall = 1 if fit == "page" else False
                if orientation == "portrait":
                    ps.Orientation = 1
                elif orientation == "landscape":
                    ps.Orientation = 2
                if paper == "A4":
                    ps.PaperSize = 9
                elif paper == "A3":
                    ps.PaperSize = 8
                if gridlines:
                    ps.PrintGridlines = True
            try:
                app.PrintCommunication = True
            except Exception:
                pass
        target = wb if scope == "all" else wb.ActiveSheet
        try:
            target.ExportAsFixedFormat(Type=0, Filename=str(dst), Quality=0 if quality == "print" else 1,
                                       IncludeDocProperties=True, IgnorePrintAreas=ignore_print_areas,
                                       OpenAfterPublish=False)
        except Exception as e:
            raise ToolError("Excel dosyasında yazdırılacak içerik bulunamadı ya da dışa aktarılamadı.") from e
    finally:
        wb.Close(SaveChanges=False)


def excel_save_as(job, src: Path, dst: Path, fmt: int):
    app = _app(job, "excel")
    try:
        wb = open_excel(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        if fmt == 51 and wb.HasVBProject:
            fmt = 52
            dst = dst.with_suffix(".xlsm")
        wb.SaveAs(str(dst), FileFormat=fmt, ConflictResolution=2)
    finally:
        wb.Close(SaveChanges=False)
    return dst


# ------------------------------------------------------------------ PowerPoint
PPT_OUTPUT = {"slides": 1, "notes": 5, "h1": 10, "h2": 2, "h3": 3, "h4": 8, "h6": 4, "h9": 9, "outline": 6}


def open_ppt(app, src: Path):
    return app.Presentations.Open(str(src), ReadOnly=True, Untitled=False, WithWindow=False)


def ppt_to_pdf(job, src: Path, dst: Path, output: str = "slides", hidden: bool = False, quality: str = "print"):
    app = _app(job, "powerpoint")
    try:
        pres = open_ppt(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        # Sıralı argümanlar: Path, FixedFormatType, Intent, FrameSlides, HandoutOrder, OutputType,
        # PrintHiddenSlides, PrintRange, RangeType (anahtar sözcükle verilince pywin32 hata veriyor)
        pres.ExportAsFixedFormat(str(dst), 2, 2 if quality == "print" else 1, 0, 1,
                                 PPT_OUTPUT.get(output, 1), -1 if hidden else 0, None, 1)
    finally:
        pres.Close()


def ppt_save_as(job, src: Path, dst: Path, fmt: int):
    app = _app(job, "powerpoint")
    try:
        pres = open_ppt(app, src)
    except Exception as e:
        raise ToolError(_open_error(e)) from e
    try:
        if fmt == 24 and pres.HasVBProject:
            fmt = 25
            dst = dst.with_suffix(".pptm")
        pres.SaveAs(str(dst), fmt)
    finally:
        pres.Close()
    return dst


def _open_error(e: Exception) -> str:
    text = str(e).lower()
    if "password" in text or "parola" in text or "şifre" in text:
        return "Dosya şifreli; Office dosyasının şifresini kaldırıp tekrar deneyin."
    return "Office dosyayı açamadı (bozuk, şifreli ya da desteklenmeyen biçim olabilir)."
