"""Toplu yeniden adlandırmanın arayüzden bağımsız çekirdeği: yeni adların hesaplanması, çakışma denetimi,
güvenli uygulama (iki aşamalı) ve geri alma."""
from __future__ import annotations

import json
import os
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .paths import data_dir

FORBIDDEN = '\\/:*?"<>|'
RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
DATE_FORMATS = {"iso": "%Y-%m-%d", "tr": "%d.%m.%Y", "compact": "%Y%m%d"}
TOKENS = [("{ad}", "Şimdiki ad"), ("{n}", "Sıra numarası"), ("{tarih}", "Dosyanın tarihi"), ("{bugün}", "Bugünün tarihi"),
          ("{klasör}", "Klasör adı")]
_TR_PLAIN = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def tr_upper(s: str) -> str:
    return s.replace("i", "İ").replace("ı", "I").upper()


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def tr_title(s: str) -> str:
    return re.sub(r"[^\W\d_]+", lambda m: tr_upper(m.group(0)[0]) + tr_lower(m.group(0)[1:]), s)


@dataclass
class Rules:
    pattern: str = "{ad}"
    find: str = ""
    replace: str = ""
    match_case: bool = False
    regex: bool = False
    start: int = 1
    step: int = 1
    digits: int = 3
    case: str = "keep"  # keep | upper | lower | title
    plain_tr: bool = False  # ç→c, ş→s …
    spaces: str = "keep"  # keep | underscore | dash | remove
    lower_ext: bool = False
    date_format: str = "iso"
    sort: str = "added"  # added | name | date | size


@dataclass
class Row:
    src: Path
    new_name: str
    status: str = "ok"  # ok | same | error
    message: str = ""


_TR_ORDER = {c: i for i, c in enumerate(" -_.,()aâbcçdefgğhıiîjklmnoöpqrsştuûüvwxyz")}


def tr_key(s: str) -> tuple:
    """Türkçe alfabe sırası (ç c'den, ı i'den, ş s'den hemen sonra/önce doğru yerde) için sıralama anahtarı."""
    return tuple(_TR_ORDER.get(c, 1000 + ord(c)) for c in tr_lower(s))


def natural_key(s: str):
    """Doğal sıra: 'Rapor 2' < 'Rapor 10'; harfler Türkçe alfabeye göre."""
    return [int(p) if p.isdigit() else tr_key(p) for p in re.split(r"(\d+)", s)]


def sort_files(files: list[Path], how: str) -> list[Path]:
    if how == "name":
        return sorted(files, key=lambda p: natural_key(p.name))
    if how == "date":
        return sorted(files, key=lambda p: (_mtime(p), natural_key(p.name)))
    if how == "size":
        return sorted(files, key=lambda p: (_size(p), natural_key(p.name)))
    return list(files)


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def _size(p: Path) -> int:
    try:
        return p.stat().st_size
    except OSError:
        return 0


def new_stem(p: Path, index: int, r: Rules) -> str:
    """Tek dosyanın yeni adını (uzantısız) hesaplar. index: listede 0'dan başlayan sıra."""
    stem = p.stem
    if r.find:
        if r.regex:
            stem = re.sub(r.find, r.replace, stem, flags=0 if r.match_case else re.IGNORECASE)
        elif r.match_case:
            stem = stem.replace(r.find, r.replace)
        else:
            stem = re.sub(re.escape(r.find), r.replace.replace("\\", "\\\\"), stem, flags=re.IGNORECASE)
    fmt = DATE_FORMATS.get(r.date_format, "%Y-%m-%d")
    number = str(r.start + index * r.step).zfill(max(1, r.digits))
    values = {"{ad}": stem, "{n}": number, "{tarih}": datetime.fromtimestamp(_mtime(p)).strftime(fmt),
              "{bugün}": date.today().strftime(fmt), "{klasör}": p.parent.name}
    out = re.sub(r"\{(ad|n|tarih|bugün|klasör)\}", lambda m: values[m.group(0)], r.pattern or "{ad}")
    if r.plain_tr:
        out = out.translate(_TR_PLAIN)
    if r.case == "upper":
        out = tr_upper(out) if not r.plain_tr else out.upper()
    elif r.case == "lower":
        out = tr_lower(out) if not r.plain_tr else out.lower()
    elif r.case == "title":
        out = tr_title(out)
    if r.spaces == "underscore":
        out = re.sub(r"\s+", "_", out.strip())
    elif r.spaces == "dash":
        out = re.sub(r"\s+", "-", out.strip())
    elif r.spaces == "remove":
        out = re.sub(r"\s+", "", out)
    return out.strip().rstrip(".")


def check_name(name: str) -> str:
    """Windows'ta geçersiz adlar için açıklama döndürür; ad uygunsa boş."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if not stem.strip():
        return "Ad boş kalıyor"
    bad = sorted({c for c in name if c in FORBIDDEN or ord(c) < 32})
    if bad:
        return "Geçersiz karakter: " + " ".join(bad)
    if stem.strip().upper() in RESERVED:
        return "Windows'un ayırdığı bir ad"
    if len(name) > 240:
        return "Ad çok uzun"
    return ""


def plan(files: list[Path], r: Rules) -> list[Row]:
    """Kurallara göre her dosyanın yeni adını ve durumunu hesaplar (dosyalara dokunmaz)."""
    rows: list[Row] = []
    ordered = sort_files(files, r.sort)
    try:
        if r.find and r.regex:
            re.compile(r.find)
    except re.error as e:
        return [Row(p, p.name, "error", f"Düzenli ifade hatalı: {e}") for p in ordered]
    for i, p in enumerate(ordered):
        try:
            stem = new_stem(p, i, r)
        except (re.error, IndexError) as e:
            rows.append(Row(p, p.name, "error", f"Değiştirme ifadesi hatalı: {e}"))
            continue
        ext = p.suffix.lower() if r.lower_ext else p.suffix
        name = stem + ext
        msg = check_name(name)
        rows.append(Row(p, name, "error" if msg else ("same" if name == p.name else "ok"), msg))
    # çakışmalar: aynı klasörde aynı yeni ad (büyük/küçük harf ayrımı olmadan)
    seen: dict[tuple, int] = {}
    for row in rows:
        key = (str(row.src.parent).lower(), row.new_name.lower())
        seen[key] = seen.get(key, 0) + 1
    moving = {str(row.src).lower() for row in rows}
    for row in rows:
        if row.status == "error":
            continue
        key = (str(row.src.parent).lower(), row.new_name.lower())
        if seen[key] > 1:
            row.status, row.message = "error", "Aynı ad birden çok dosyaya veriliyor"
            continue
        target = row.src.with_name(row.new_name)
        if row.status == "ok" and str(target).lower() != str(row.src).lower() and target.exists() \
                and str(target).lower() not in moving:
            row.status, row.message = "error", "Bu adda başka bir dosya zaten var"
    return rows


def _log_path() -> Path:
    return data_dir() / "son_adlandirma.json"


@dataclass
class Outcome:
    renamed: list[tuple[Path, Path]] = field(default_factory=list)  # (eski, yeni)
    failed: list[tuple[Path, str]] = field(default_factory=list)


def apply(rows: list[Row]) -> Outcome:
    """Adları değiştirir. Önce geçici ada, sonra asıl ada taşır; böylece adların yer değiştirmesi de sorunsuz olur."""
    todo = [r for r in rows if r.status == "ok"]
    out = Outcome()
    staged: list[tuple[Path, Path, Path]] = []  # (eski, geçici, yeni)
    for r in todo:
        tmp = r.src.with_name(f".~adlandir-{uuid.uuid4().hex[:10]}{r.src.suffix}")
        try:
            os.rename(r.src, tmp)
            staged.append((r.src, tmp, r.src.with_name(r.new_name)))
        except OSError as e:
            out.failed.append((r.src, _os_message(e)))
    for old, tmp, new in staged:
        try:
            if new.exists():
                raise FileExistsError("Bu adda başka bir dosya var")
            os.rename(tmp, new)
            out.renamed.append((old, new))
        except OSError as e:
            out.failed.append((old, _os_message(e)))
            try:
                os.rename(tmp, old)  # eski adına geri dön
            except OSError:
                out.failed.append((tmp, "Geçici adla kaldı"))
    if out.renamed:
        save_log(out.renamed)
    return out


def _os_message(e: OSError) -> str:
    if isinstance(e, PermissionError):
        return "Dosya başka bir programda açık ya da izin yok"
    if isinstance(e, FileNotFoundError):
        return "Dosya bulunamadı"
    if isinstance(e, FileExistsError):
        return "Bu adda başka bir dosya var"
    return str(e.strerror or e)


def save_log(pairs: list[tuple[Path, Path]]):
    try:
        _log_path().write_text(json.dumps({"when": datetime.now().isoformat(timespec="seconds"),
                                           "pairs": [[str(a), str(b)] for a, b in pairs]}, ensure_ascii=False),
                               encoding="utf-8")
    except OSError:
        pass


def load_log() -> tuple[str, list[tuple[Path, Path]]]:
    try:
        d = json.loads(_log_path().read_text(encoding="utf-8"))
        return d.get("when", ""), [(Path(a), Path(b)) for a, b in d.get("pairs", [])]
    except (OSError, ValueError, TypeError):
        return "", []


def undo_last() -> Outcome:
    """Son toplu adlandırmayı geri alır (dosyalar hâlâ yeni adlarıyla duruyorsa)."""
    _when, pairs = load_log()
    out = Outcome()
    staged = []
    for old, new in pairs:
        if not new.exists():
            out.failed.append((new, "Dosya artık yerinde değil"))
            continue
        tmp = new.with_name(f".~adlandir-{uuid.uuid4().hex[:10]}{new.suffix}")
        try:
            os.rename(new, tmp)
            staged.append((old, tmp, new))
        except OSError as e:
            out.failed.append((new, _os_message(e)))
    for old, tmp, new in staged:
        try:
            if old.exists():
                raise FileExistsError()
            os.rename(tmp, old)
            out.renamed.append((new, old))
        except OSError as e:
            out.failed.append((new, _os_message(e)))
            try:
                os.rename(tmp, new)
            except OSError:
                pass
    try:
        _log_path().unlink()
    except OSError:
        pass
    return out
