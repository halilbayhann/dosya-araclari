"""Araç tanımları, iş (Job) yürütme ve iş akışı altyapısı. Arayüzden bağımsızdır."""
from __future__ import annotations

import shutil
import tempfile
import threading
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from .paths import data_dir

CATEGORIES = [
    ("to_pdf", "PDF'ye Dönüştür", "#E5533D"),
    ("from_pdf", "PDF'den Dönüştür", "#2B7DE9"),
    ("convert", "Diğer Dönüşümler ve OCR", "#8B5CF6"),
    ("pages", "Sayfa İşlemleri", "#E8930C"),
    ("edit", "PDF Düzenleme", "#10A37F"),
    ("security", "Güvenlik ve Bakım", "#52627A"),
    ("compress", "Sıkıştırma", "#0EA5B7"),
    ("photo", "Fotoğraf Araçları", "#DB4C8F"),
    ("official", "Resmî Yazışma", "#B7791F"),
    ("utility", "Pratik Araçlar", "#4D8B31"),
    ("general", "Program", "#6366F1"),
]
CATEGORY_NAMES = {c[0]: c[1] for c in CATEGORIES}
CATEGORY_COLORS = {c[0]: c[2] for c in CATEGORIES}


class Cancelled(Exception):
    pass


class ToolError(Exception):
    """Kullanıcıya olduğu gibi gösterilecek hata."""


@dataclass
class Option:
    key: str
    label: str
    kind: str = "text"  # text multiline password int float bool choice color file pages region
    default: Any = None
    choices: Sequence[tuple[Any, str]] = ()
    minimum: float = 0
    maximum: float = 1_000_000
    step: float = 1
    suffix: str = ""
    help: str = ""
    placeholder: str = ""
    file_filter: str = ""
    show_if: dict | None = None

    def visible(self, values: dict) -> bool:
        if not self.show_if:
            return True
        for key, want in self.show_if.items():
            have = values.get(key)
            if isinstance(want, (tuple, list, set)):
                if have not in want:
                    return False
            elif have != want:
                return False
        return True


@dataclass
class Tool:
    id: str
    name: str
    category: str
    description: str
    icon: str
    inputs: tuple[str, ...] = ()
    run: Callable | None = None
    options: list[Option] = field(default_factory=list)
    batch: bool = True  # True: her dosya için ayrı çalışır; False: tüm dosyalar birlikte
    min_files: int = 1
    max_files: int = 0
    needs: tuple[str, ...] = ()  # office, ocr, edge
    custom: str | None = None  # özel sayfa anahtarı
    prefill: Callable[[list[Path]], dict] | None = None
    note: str = ""
    keywords: str = ""
    number: int = 0
    no_files: bool = False  # girdi dosyası almaz (ör. QR kod oluşturma); dosya listesi gösterilmez
    start_text: str = ""  # başlat düğmesinin yazısı (boşsa araç adı)
    preview: Callable[[dict], tuple] | None = None  # no_files araçlarında canlı önizleme: (QImage|None, açıklama)

    def accepts(self, path: Path) -> bool:
        return "*" in self.inputs or path.suffix.lower() in self.inputs

    def defaults(self) -> dict:
        return {o.key: o.default for o in self.options}


TOOLS: dict[str, Tool] = {}


def register(tool: Tool) -> Tool:
    TOOLS[tool.id] = tool
    return tool


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        cand = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not cand.exists():
            return cand
        i += 1


def safe_name(name: str, limit: int = 150) -> str:
    bad = '<>:"/\\|?*\n\r\t'
    s = "".join("_" if c in bad else c for c in name).strip().rstrip(".")
    return (s or "dosya")[:limit]


def friendly_error(e: BaseException) -> str:
    if isinstance(e, ToolError):
        return str(e)
    if isinstance(e, PermissionError):
        return "Dosyaya erişilemedi. Başka bir programda açık olabilir ya da bu klasöre yazma izniniz yok."
    if isinstance(e, FileNotFoundError):
        return f"Dosya bulunamadı: {e.filename or e}"
    name = type(e).__name__
    if name in ("FileDataError", "EmptyFileError"):
        return "Dosya bozuk ya da desteklenmeyen biçimde."
    if name == "UnidentifiedImageError":
        return "Resim dosyası okunamadı (bozuk ya da desteklenmeyen biçim)."
    if name == "com_error":
        try:
            detail = e.args[2][2] if e.args[2] else e.args[1]
        except (IndexError, TypeError):
            detail = str(e)
        return f"Office hatası: {detail}"
    msg = str(e).strip()
    return f"{name}: {msg}" if msg else name


def log_exception(context: str):
    try:
        with open(data_dir() / "hata_kaydi.log", "a", encoding="utf-8") as fh:
            fh.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] {context}\n{traceback.format_exc()}")
    except OSError:
        pass


class Job:
    def __init__(self, tool: Tool, files: Sequence[Path], opts: dict | None = None,
                 out_dir: Path | None = None, on_progress: Callable | None = None,
                 on_log: Callable | None = None, cancel_event: threading.Event | None = None,
                 keep_names: bool = False):
        self.tool = tool
        self.files = [Path(f) for f in files]
        self.opts = tool.defaults()
        self.opts.update(opts or {})
        self.fixed_out_dir = Path(out_dir) if out_dir else None
        self.keep_names = keep_names
        self._on_progress = on_progress
        self._on_log = on_log
        self._cancel = cancel_event or threading.Event()
        self._base, self._span = 0.0, 1.0
        self._resources: dict[str, tuple[Any, Any]] = {}
        self._tmp: Path | None = None
        self._cancel_hooks: list[Callable] = []

    def __getitem__(self, key):
        return self.opts.get(key)

    def cancel(self):
        """Arayüz iş parçacığından çağrılır: bayrağı kaldırır, takılmış dış işlemleri sonlandırır."""
        self._cancel.set()
        for hook in list(self._cancel_hooks):
            try:
                hook()
            except Exception:
                pass

    def add_cancel_hook(self, hook: Callable):
        self._cancel_hooks.append(hook)

    # --- ilerleme / günlük ---
    def check(self):
        if self._cancel.is_set():
            raise Cancelled()

    def progress(self, frac: float, text: str | None = None):
        self.check()
        if self._on_progress:
            self._on_progress(self._base + max(0.0, min(1.0, frac)) * self._span, text)

    def log(self, msg: str):
        if self._on_log:
            self._on_log(msg)

    # --- çıktı yolları ---
    def out_dir_for(self, src: Path | None) -> Path:
        if self.fixed_out_dir:
            d = self.fixed_out_dir
        elif src is not None:
            d = Path(src).parent
        else:
            d = Path.home() / "Documents"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def out(self, src: Path | None, suffix: str = "", ext: str | None = None, name: str | None = None,
            folder: Path | None = None) -> Path:
        if self.keep_names and src is not None and name is None:
            suffix = ""
        ext = ext if ext is not None else (src.suffix if src else "")
        base = safe_name(name if name else f"{Path(src).stem if src else 'cikti'}{suffix}")
        d = folder or self.out_dir_for(src)
        return unique_path(d / f"{base}{ext}")

    def out_folder(self, src: Path, suffix: str) -> Path:
        base = self.out_dir_for(src) / safe_name(f"{src.stem}{suffix}")
        d = base
        i = 2
        while d.exists():
            d = base.with_name(f"{base.name} ({i})")
            i += 1
        d.mkdir(parents=True)
        return d

    def tmp(self) -> Path:
        if self._tmp is None:
            self._tmp = Path(tempfile.mkdtemp(prefix="dosyaaraclari_"))
        return self._tmp

    # --- paylaşılan kaynaklar (ör. Office uygulaması) ---
    def resource(self, key: str, factory: Callable):
        if key not in self._resources:
            cm = factory()
            obj = cm.__enter__()
            self._resources[key] = (cm, obj)
        return self._resources[key][1]

    def close(self):
        for cm, _ in reversed(list(self._resources.values())):
            try:
                cm.__exit__(None, None, None)
            except Exception:
                log_exception("kaynak kapatma")
        self._resources.clear()
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None


@dataclass
class Result:
    outputs: list[Path] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    cancelled: bool = False


def execute(job: Job) -> Result:
    tool = job.tool
    res = Result()
    try:
        if tool.batch:
            n = len(job.files)
            for i, f in enumerate(job.files):
                job._base, job._span = i / n, 1 / n
                job.progress(0, f"{i + 1}/{n}  {f.name}")
                job.log(f"▶ {f.name}")
                try:
                    outs = tool.run(job, f) or []
                    for o in outs:
                        job.log(f"   ✔ {Path(o).name}")
                    res.outputs.extend(Path(o) for o in outs)
                except Cancelled:
                    raise
                except Exception as e:
                    if not isinstance(e, ToolError):
                        log_exception(f"{tool.id}: {f}")
                    msg = friendly_error(e)
                    res.errors.append((f.name, msg))
                    job.log(f"   ✖ {msg}")
        else:
            job._base, job._span = 0.0, 1.0
            job.progress(0, "Hazırlanıyor…")
            try:
                outs = tool.run(job) or []
                for o in outs:
                    job.log(f"✔ {Path(o).name}")
                res.outputs.extend(Path(o) for o in outs)
            except Cancelled:
                raise
            except Exception as e:
                if not isinstance(e, ToolError):
                    log_exception(tool.id)
                msg = friendly_error(e)
                res.errors.append(("", msg))
                job.log(f"✖ {msg}")
        job._base, job._span = 0.0, 1.0
        if job._on_progress:
            job._on_progress(1.0, "Tamamlandı")
    except Cancelled:
        res.cancelled = True
        job.log("■ İşlem iptal edildi.")
    finally:
        job.close()
    return res


def run_workflow(steps: list[dict], files: Sequence[Path], out_dir: Path | None,
                 on_progress: Callable | None = None, on_log: Callable | None = None,
                 cancel_event: threading.Event | None = None) -> Result:
    """steps: [{"tool": id, "options": {...}}]. Her adımın çıktısı bir sonrakinin girdisi olur."""
    files = [Path(f) for f in files]
    final_dir = out_dir or (files[0].parent if files else Path.home() / "Documents")
    temp_dirs: list[Path] = []
    current = files
    total = Result()
    n = len(steps)
    try:
        for si, step in enumerate(steps):
            tool = TOOLS[step["tool"]]
            usable = [f for f in current if tool.accepts(f)]
            skipped = [f for f in current if not tool.accepts(f)]
            if on_log:
                on_log(f"━━ Adım {si + 1}/{n}: {tool.name} ━━")
                for f in skipped:
                    on_log(f"   (atlandı, bu adıma uygun değil: {f.name})")
            if len(usable) < max(1, tool.min_files):
                total.errors.append((tool.name, "Bu adım için uygun dosya yok."))
                if on_log:
                    on_log("✖ Bu adım için uygun dosya yok; iş akışı durduruldu.")
                break
            last = si == n - 1
            if last:
                step_dir = final_dir
            else:
                step_dir = Path(tempfile.mkdtemp(prefix="dosyaaraclari_akis_"))
                temp_dirs.append(step_dir)

            def prog(frac, text, _si=si):
                if on_progress:
                    on_progress((_si + frac) / n, f"Adım {_si + 1}/{n} · {text or ''}")

            job = Job(tool, usable, step.get("options"), step_dir, prog, on_log, cancel_event,
                      keep_names=not last)
            res = execute(job)
            total.errors.extend(res.errors)
            if res.cancelled:
                total.cancelled = True
                break
            if not res.outputs:
                if on_log:
                    on_log("✖ Bu adım çıktı üretmedi; iş akışı durduruldu.")
                break
            current = res.outputs
            if last:
                total.outputs = res.outputs
    finally:
        for d in temp_dirs:
            shutil.rmtree(d, ignore_errors=True)
    return total
