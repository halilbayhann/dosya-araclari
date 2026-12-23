"""PDF Sayfa Düzenleyici veri modeli (arayüzden bağımsız).

Çalışma alanı = kaynak dosyalar + belgeler (satırlar). Her belge, kaynak sayfalarına işaret eden
PageRef'lerin sıralı listesidir; kaydedilince bu sıradan yeni bir PDF üretilir. Kaynaklar hiç değişmez.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass, field, replace
from pathlib import Path

import pymupdf as fitz

from ..core import ToolError, safe_name, unique_path
from ..ops.compress import shrink_document
from ..ops.pages import image_page, nup_doc
from ..utils import (IMAGE_EXTS, MM, PAGE_SIZES, PDF_EXTS, anchor_point, draw_text, open_pdf, parse_page_groups,
                     text_width, upright_copy)

COLORS = ["#2B7DE9", "#E8930C", "#10A37F", "#DB4C8F", "#8B5CF6", "#E5533D", "#0EA5B7", "#7C8B2E",
          "#B5651D", "#52627A", "#C2410C", "#0F766E"]
UNDO_LIMIT = 150
COMPRESS_LEVELS = {"medium": (150, 72), "high": (110, 55)}
NUMBER_STYLES = {"bc": ("bc", "{n}"), "bc_total": ("bc", "Sayfa {n} / {t}"), "br": ("br", "{n}")}


@dataclass
class SaveOptions:
    compress: str = "none"  # none | medium | high
    paper: str = "keep"  # keep | A4
    numbers: str = "none"  # none | bc | bc_total | br
    bookmarks: bool = True
    password: str = ""  # yalnızca bu oturum için; diske yazılmaz

    def to_dict(self) -> dict:
        return {"compress": self.compress, "paper": self.paper, "numbers": self.numbers, "bookmarks": self.bookmarks}

    @classmethod
    def from_dict(cls, d: dict | None) -> "SaveOptions":
        d = d or {}
        return cls(d.get("compress", "none"), d.get("paper", "keep"), d.get("numbers", "none"),
                   bool(d.get("bookmarks", True)))

    def summary(self) -> str:
        parts = []
        if self.compress != "none":
            parts.append({"medium": "sıkıştırma", "high": "yüksek sıkıştırma"}[self.compress])
        if self.paper != "keep":
            parts.append(f"{self.paper}'e sığdır")
        if self.numbers != "none":
            parts.append("sayfa no.")
        if self.password:
            parts.append("şifreli")
        return ", ".join(parts) if parts else "ek işlem yok"


def fit_to_paper(doc: fitz.Document, paper: str = "A4") -> fitz.Document:
    """Her sayfayı (yönüne göre dikey/yatay) aynı kâğıt boyutuna oranını koruyarak sığdırır."""
    up = upright_copy(doc)
    out = fitz.open()
    W, H = PAGE_SIZES[paper]
    for i, page in enumerate(up):
        r = page.rect
        w, h = (H, W) if r.width > r.height else (W, H)
        if abs(r.width - w) < 3 and abs(r.height - h) < 3:
            out.insert_pdf(up, from_page=i, to_page=i)  # zaten bu boyutta: olduğu gibi
        else:
            out.new_page(width=w, height=h).show_pdf_page(fitz.Rect(0, 0, w, h), up, i, keep_proportion=True)
    up.close()
    return out


def add_page_numbers(doc: fitz.Document, style: str):
    pos, fmt = NUMBER_STYLES[style]
    total = doc.page_count
    for i, page in enumerate(doc):
        text = fmt.replace("{n}", str(i + 1)).replace("{t}", str(total))
        w = text_width(text, 10)
        x, y = anchor_point(page.rect, pos, w, 10, 10 * MM)
        draw_text(page, x, y + 8, text, 10, "arial", "#333333")


@dataclass(frozen=True)
class PageRef:
    uid: str
    src: int | None  # None = boş sayfa
    index: int = 0
    rot: int = 0  # kaynağın kendi dönüşüne eklenen açı
    w: float = 0.0  # boş sayfa boyutu
    h: float = 0.0


@dataclass
class Row:
    uid: str
    name: str
    pages: list[PageRef] = field(default_factory=list)
    nup: int = 1


@dataclass
class Source:
    id: int
    path: Path
    color: str
    doc: fitz.Document
    pdf_bytes: bytes | None = None  # resim kaynakları için (küçük resim iş parçacığı kendi kopyasını açar)

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def page_count(self) -> int:
        return self.doc.page_count


class Workspace:
    def __init__(self):
        self.sources: dict[int, Source] = {}
        self.active: set[int] = set()
        self.rows: list[Row] = []
        self.undo_stack: list = []
        self.redo_stack: list = []
        self._ids = itertools.count(1)
        self.options = SaveOptions()

    # ---------------------------------------------------------------- yardımcılar
    def _uid(self, prefix: str = "p") -> str:
        return f"{prefix}{next(self._ids)}"

    def row(self, uid: str) -> Row:
        return next(r for r in self.rows if r.uid == uid)

    def locate(self, page_uid: str) -> tuple[Row, int]:
        for r in self.rows:
            for i, p in enumerate(r.pages):
                if p.uid == page_uid:
                    return r, i
        raise KeyError(page_uid)

    def total_pages(self) -> int:
        return sum(len(r.pages) for r in self.rows)

    def unique_name(self, base: str) -> str:
        names = {r.name for r in self.rows}
        if base not in names:
            return base
        for i in itertools.count(2):
            if f"{base}_{i}" not in names:
                return f"{base}_{i}"

    def page_size(self, ref: PageRef) -> tuple[float, float]:
        if ref.src is None:
            w, h = ref.w, ref.h
        else:
            r = self.sources[ref.src].doc[ref.index].rect
            w, h = r.width, r.height
        return (h, w) if ref.rot % 180 else (w, h)

    def size_text(self, ref: PageRef) -> str:
        """Görünen sayfa boyutu: 'A4 dikey', 'Letter yatay' ya da '210 × 99 mm'."""
        w, h = self.page_size(ref)
        for name, (pw, ph) in PAGE_SIZES.items():
            if abs(w - pw) < 6 and abs(h - ph) < 6:
                return f"{name} dikey"
            if abs(w - ph) < 6 and abs(h - pw) < 6:
                return f"{name} yatay"
        return f"{w / MM:.0f} × {h / MM:.0f} mm"

    def label(self, ref: PageRef) -> str:
        if ref.src is None:
            return "Boş sayfa"
        return f"{self.sources[ref.src].path.stem} · s.{ref.index + 1}"

    # ---------------------------------------------------------------- geri al / yinele
    def snapshot(self):
        return (tuple((r.uid, r.name, r.nup, tuple(r.pages)) for r in self.rows), frozenset(self.active))

    def _restore(self, snap):
        rows, active = snap
        self.rows = [Row(uid, name, list(pages), nup) for uid, name, nup, pages in rows]
        self.active = set(active)

    def checkpoint(self):
        """Her değişiklikten önce çağrılır."""
        self.undo_stack.append(self.snapshot())
        del self.undo_stack[:-UNDO_LIMIT]
        self.redo_stack.clear()

    def undo(self) -> bool:
        if not self.undo_stack:
            return False
        self.redo_stack.append(self.snapshot())
        self._restore(self.undo_stack.pop())
        return True

    def redo(self) -> bool:
        if not self.redo_stack:
            return False
        self.undo_stack.append(self.snapshot())
        self._restore(self.redo_stack.pop())
        return True

    # ---------------------------------------------------------------- kaynaklar
    def open_source(self, path: Path) -> Source:
        path = Path(path)
        for s in self.sources.values():
            if s.path == path:
                self.active.add(s.id)
                return s
        ext = path.suffix.lower()
        pdf_bytes = None
        if ext in PDF_EXTS:
            doc = open_pdf(path)
        elif ext in IMAGE_EXTS:
            doc = fitz.open()
            image_page(doc, path)
            pdf_bytes = doc.tobytes()
        else:
            raise ToolError(f"{path.name}: desteklenmeyen dosya türü (PDF ya da resim olmalı).")
        sid = next(self._ids)
        used = {s.color for s in self.sources.values() if s.id in self.active}
        color = next((c for c in COLORS if c not in used), COLORS[sid % len(COLORS)])
        src = Source(sid, path, color, doc, pdf_bytes)
        self.sources[sid] = src
        self.active.add(sid)
        return src

    def add_files(self, paths, row_uid: str | None = None, index: int | None = None) -> tuple[list[str], list[str]]:
        """Dosyaları ekler. row_uid verilirse o belgeye, yoksa her dosya yeni bir belge olur."""
        errors: list[str] = []
        opened = []
        for p in paths:
            try:
                opened.append(self.open_source(Path(p)))
            except ToolError as e:
                errors.append(str(e) if Path(p).name in str(e) else f"{Path(p).name}: {e}")
            except Exception:
                errors.append(f"{Path(p).name}: açılamadı (bozuk olabilir).")
        if not opened:
            return [], errors
        self.checkpoint()
        new_rows = []
        if row_uid is not None:
            row = self.row(row_uid)
            refs = [PageRef(self._uid(), s.id, i) for s in opened for i in range(s.page_count)]
            at = len(row.pages) if index is None else index
            row.pages[at:at] = refs
        else:
            for s in opened:
                r = Row(self._uid("r"), self.unique_name(s.path.stem),
                        [PageRef(self._uid(), s.id, i) for i in range(s.page_count)])
                self.rows.append(r)
                new_rows.append(r.uid)
        return new_rows, errors

    def remove_source(self, sid: int):
        self.checkpoint()
        for r in self.rows:
            r.pages = [p for p in r.pages if p.src != sid]
        self.active.discard(sid)

    def visible_sources(self) -> list[Source]:
        used = {p.src for r in self.rows for p in r.pages}
        return [s for s in self.sources.values() if s.id in self.active and s.id in used]

    # ---------------------------------------------------------------- belge (satır) işlemleri
    def new_row(self, name: str | None = None, pages=None, after: str | None = None, checkpoint=True) -> Row:
        if checkpoint:
            self.checkpoint()
        r = Row(self._uid("r"), self.unique_name(name or "Yeni belge"), list(pages or []))
        if after is None:
            self.rows.append(r)
        else:
            self.rows.insert(self.rows.index(self.row(after)) + 1, r)
        return r

    def remove_row(self, uid: str):
        self.checkpoint()
        self.rows = [r for r in self.rows if r.uid != uid]

    def move_row(self, uid: str, delta: int):
        i = self.rows.index(self.row(uid))
        j = i + delta
        if 0 <= j < len(self.rows):
            self.checkpoint()
            self.rows[i], self.rows[j] = self.rows[j], self.rows[i]

    def copy_row(self, uid: str) -> Row:
        src = self.row(uid)
        self.checkpoint()
        r = self.new_row(src.name + "_kopya", [replace(p, uid=self._uid()) for p in src.pages], after=uid,
                         checkpoint=False)
        r.nup = src.nup
        return r

    def reverse_row(self, uid: str):
        self.checkpoint()
        r = self.row(uid)
        r.pages.reverse()

    def set_nup(self, uid: str, k: int):
        r = self.row(uid)
        if r.nup != k:
            self.checkpoint()
            r.nup = k

    def merge_down(self, uid: str):
        i = self.rows.index(self.row(uid))
        if i + 1 >= len(self.rows):
            return
        self.checkpoint()
        self.rows[i].pages.extend(self.rows[i + 1].pages)
        del self.rows[i + 1]

    def merge_all(self):
        rows = [r for r in self.rows if r.pages]
        if len(rows) < 2:
            return
        self.checkpoint()
        first = rows[0]
        for r in rows[1:]:
            first.pages.extend(r.pages)
        self.rows = [first]

    def split_at(self, page_uid: str) -> Row | None:
        """Sayfayı ve sonrasını, hemen altında yeni bir belgeye ayırır."""
        row, i = self.locate(page_uid)
        if i == 0:
            return None
        self.checkpoint()
        tail = row.pages[i:]
        del row.pages[i:]
        return self.new_row(row.name, tail, after=row.uid, checkpoint=False)

    def split_groups(self, uid: str, groups: list[list[int]]) -> bool:
        row = self.row(uid)
        groups = [g for g in groups if g]
        if len(groups) < 2:
            return False
        self.checkpoint()
        pos = self.rows.index(row)
        del self.rows[pos]
        seen: set[str] = set()
        for k, g in enumerate(groups):
            pages = []
            for i in g:
                p = row.pages[i]
                if p.uid in seen:  # aynı sayfa iki aralıkta: kopyası oluşturulur
                    p = replace(p, uid=self._uid())
                seen.add(p.uid)
                pages.append(p)
            # ilk parça asıl adı alır, diğerleri sıradaki boş numarayı (ornek_2, ornek_3…)
            self.rows.insert(pos + k, Row(self._uid("r"), self.unique_name(row.name), pages, row.nup))
        return True

    def split_every(self, uid: str, n: int) -> bool:
        cnt = len(self.row(uid).pages)
        n = max(1, n)
        return self.split_groups(uid, [list(range(i, min(i + n, cnt))) for i in range(0, cnt, n)])

    def split_ranges(self, uid: str, spec: str) -> bool:
        cnt = len(self.row(uid).pages)
        groups = parse_page_groups(spec, cnt)
        # aralıklara girmeyen sayfalar son belgede toplanır, kaybolmaz
        used = {i for g in groups for i in g}
        rest = [i for i in range(cnt) if i not in used]
        return self.split_groups(uid, groups + ([rest] if rest else []))

    # ---------------------------------------------------------------- sayfa işlemleri
    def move(self, uids: list[str], row_uid: str, index: int, copy: bool = False) -> list[str]:
        """Sayfaları hedef belgede index konumuna taşır (ya da kopyalar). Yeni/taşınan uid'leri döndürür."""
        uidset = set(uids)
        refs = [p for r in self.rows for p in r.pages if p.uid in uidset]
        if not refs:
            return []
        target = self.row(row_uid)
        self.checkpoint()
        if copy:
            refs = [replace(p, uid=self._uid()) for p in refs]
        else:
            index -= sum(1 for i, p in enumerate(target.pages) if p.uid in uidset and i < index)
            for r in self.rows:
                r.pages = [p for p in r.pages if p.uid not in uidset]
        index = max(0, min(index, len(target.pages)))
        target.pages[index:index] = refs
        return [p.uid for p in refs]

    def place(self, uids: list[str], row_uid: str, final_index: int) -> list[str]:
        """Seçili sayfaları çıkarıp hedef belgede tam olarak final_index konumuna (blok hâlinde) koyar."""
        uidset = set(uids)
        refs = [p for r in self.rows for p in r.pages if p.uid in uidset]
        if not refs:
            return []
        self.checkpoint()
        for r in self.rows:
            r.pages = [p for p in r.pages if p.uid not in uidset]
        target = self.row(row_uid)
        final_index = max(0, min(final_index, len(target.pages)))
        target.pages[final_index:final_index] = refs
        return [p.uid for p in refs]

    def shift(self, uids: list[str], delta: int) -> list[str]:
        """Seçili sayfaları kendi belgelerinde bir konum öne (-1) ya da arkaya (+1) kaydırır."""
        row, first = self.locate(uids[0])
        mine = [p.uid for p in row.pages if p.uid in set(uids)]
        last = max(i for i, p in enumerate(row.pages) if p.uid in set(mine))
        if (delta < 0 and first == 0) or (delta > 0 and last == len(row.pages) - 1):
            return mine
        return self.place(mine, row.uid, first + delta)

    def delete(self, uids: list[str]):
        uidset = set(uids)
        self.checkpoint()
        for r in self.rows:
            r.pages = [p for p in r.pages if p.uid not in uidset]

    def rotate(self, uids: list[str], delta: int):
        uidset = set(uids)
        self.checkpoint()
        for r in self.rows:
            r.pages = [replace(p, rot=(p.rot + delta) % 360) if p.uid in uidset else p for p in r.pages]

    def duplicate(self, uids: list[str]) -> list[str]:
        uidset = set(uids)
        self.checkpoint()
        new_uids = []
        for r in self.rows:
            out = []
            for p in r.pages:
                out.append(p)
                if p.uid in uidset:
                    c = replace(p, uid=self._uid())
                    out.append(c)
                    new_uids.append(c.uid)
            r.pages = out
        return new_uids

    def insert_blank(self, row_uid: str, index: int) -> str:
        row = self.row(row_uid)
        near = row.pages[min(index, len(row.pages) - 1)] if row.pages else None
        w, h = self.page_size(near) if near else PAGE_SIZES["A4"]
        self.checkpoint()
        ref = PageRef(self._uid(), None, 0, 0, w, h)
        row.pages.insert(index, ref)
        return ref.uid

    def extract(self, uids: list[str], copy: bool = False, at_end: bool = False) -> Row:
        """Seçili sayfaları (sırasıyla) yeni bir belgeye taşır ya da kopyalar."""
        uidset = set(uids)
        refs = [p for r in self.rows for p in r.pages if p.uid in uidset]
        first_row, _ = self.locate(refs[0].uid)
        self.checkpoint()
        if copy:
            refs = [replace(p, uid=self._uid()) for p in refs]
        else:
            for r in self.rows:
                r.pages = [p for p in r.pages if p.uid not in uidset]
        return self.new_row(f"{first_row.name}_secilen", refs, after=None if at_end else first_row.uid,
                            checkpoint=False)

    def paste(self, refs: list[PageRef], row_uid: str, index: int) -> list[str]:
        """Panodaki sayfaların yeni kopyalarını ekler (kaldırılmış dosyalardan gelenler atlanır)."""
        self.checkpoint()
        new = [replace(p, uid=self._uid()) for p in refs if p.src is None or p.src in self.active]
        row = self.row(row_uid)
        row.pages[index:index] = new
        return [p.uid for p in new]

    def interleave(self, front_uid: str, back_uid: str | None, reverse_backs: bool) -> Row:
        """Önlü-arkalı tarama: ön yüzler ve arka yüzler sırayla dizilir (ö1, a1, ö2, a2…)."""
        front = self.row(front_uid)
        if back_uid:
            fronts, backs = list(front.pages), list(self.row(back_uid).pages)
        else:
            half = (len(front.pages) + 1) // 2
            fronts, backs = front.pages[:half], front.pages[half:]
        if reverse_backs:
            backs = backs[::-1]
        merged = []
        for i in range(max(len(fronts), len(backs))):
            if i < len(fronts):
                merged.append(fronts[i])
            if i < len(backs):
                merged.append(backs[i])
        self.checkpoint()
        front.pages = merged
        if back_uid and back_uid != front_uid:
            self.rows = [r for r in self.rows if r.uid != back_uid]
        return front

    # ---------------------------------------------------------------- çıktı
    def build(self, row: Row, opts: "SaveOptions | None" = None) -> fitz.Document:
        """Belgenin kaydedilecek/yazdırılacak son hâli (kaydetme ayarları uygulanmış)."""
        opts = self.options if opts is None else opts
        doc = self.build_pages(row)
        if not doc.page_count:
            return doc
        if opts.paper != "keep" and row.nup == 1:
            fitted = fit_to_paper(doc, opts.paper)
            doc.close()
            doc = fitted
        if row.nup > 1:
            n = nup_doc(doc, row.nup)
            doc.close()
            doc = n
        if opts.bookmarks:
            toc, last = [], None
            for i, ref in enumerate(row.pages):
                if ref.src is None or ref.src == last:
                    continue
                last = ref.src
                page_no = i // row.nup + 1
                title = self.sources[ref.src].path.stem
                if not toc or toc[-1][2] != page_no:
                    toc.append([1, title, page_no])
            if len(toc) > 1:
                doc.set_toc(toc)
        if opts.numbers != "none":
            add_page_numbers(doc, opts.numbers)
        return doc

    def build_pages(self, row: Row) -> fitz.Document:
        out = fitz.open()
        for ref in row.pages:
            if ref.src is None:
                page = out.new_page(width=ref.w or PAGE_SIZES["A4"][0], height=ref.h or PAGE_SIZES["A4"][1])
                base = 0
            else:
                out.insert_pdf(self.sources[ref.src].doc, from_page=ref.index, to_page=ref.index)
                page = out[-1]
                base = page.rotation
            if ref.rot:
                page.set_rotation((base + ref.rot) % 360)
        return out

    def save_row(self, row: Row, path: Path):
        open_paths = {s.path.resolve() for s in self.sources.values()}
        if Path(path).resolve() in open_paths:
            raise ToolError("Açık olan bir kaynak dosyanın üzerine yazılamaz; farklı bir ad seçin.")
        opts = self.options
        doc = self.build(row, opts)
        try:
            if opts.compress in COMPRESS_LEVELS:
                dpi, quality = COMPRESS_LEVELS[opts.compress]
                shrink_document(doc, dpi, quality)
            doc.set_metadata({"title": row.name, "creator": "PDF Sayfa Düzenleyici", "producer": "Dosya Araçları",
                              "creationDate": fitz.get_pdf_now(), "modDate": fitz.get_pdf_now()})
            kw = dict(garbage=4, deflate=True, use_objstms=1)
            if opts.password:
                kw.update(encryption=fitz.PDF_ENCRYPT_AES_256, user_pw=opts.password, owner_pw=opts.password,
                          permissions=-1)
            doc.save(str(path), **kw)
        finally:
            doc.close()

    def save_groups(self, row: Row, groups: list[list[int]], folder: Path) -> list[Path]:
        """Belgeyi verilen sayfa gruplarına göre ayrı PDF'ler olarak kaydeder (ekrandaki düzen değişmez)."""
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        width = len(str(len(row.pages)))
        outs = []
        for g in groups:
            if not g:
                continue
            a, b = g[0] + 1, g[-1] + 1
            if len(g) == 1:
                label = f"{a:0{width}d}"
            elif g == list(range(g[0], g[-1] + 1)):
                label = f"{a:0{width}d}-{b:0{width}d}"
            else:
                label = f"{a:0{width}d}-{b:0{width}d}_secili"
            path = unique_path(folder / f"{safe_name(row.name)}_sayfa-{label}.pdf")
            self.save_row(Row("gecici", row.name, [row.pages[i] for i in g], row.nup), path)
            outs.append(path)
        return outs

    def save_all(self, folder: Path) -> list[Path]:
        outs = []
        for r in self.rows:
            if not r.pages:
                continue
            p = unique_path(Path(folder) / f"{safe_name(r.name)}.pdf")
            self.save_row(r, p)
            outs.append(p)
        return outs

    def default_folder(self) -> Path:
        for s in self.sources.values():
            if s.id in self.active:
                return s.path.parent
        return Path.home() / "Documents"

    # ---------------------------------------------------------------- oturum
    def to_json(self) -> str:
        srcs = [{"id": s.id, "path": str(s.path), "color": s.color} for s in self.sources.values()
                if s.id in self.active]
        rows = [{"name": r.name, "nup": r.nup,
                 "pages": [[p.src, p.index, p.rot, round(p.w, 2), round(p.h, 2)] for p in r.pages]}
                for r in self.rows]
        return json.dumps({"version": 1, "sources": srcs, "rows": rows}, ensure_ascii=False)

    def load_json(self, text: str) -> list[str]:
        """Oturumu yükler; bulunamayan dosyaların adlarını döndürür."""
        data = json.loads(text)
        missing = []
        id_map: dict[int, int] = {}
        for s in data.get("sources", []):
            p = Path(s["path"])
            if not p.exists():
                missing.append(p.name)
                continue
            try:
                src = self.open_source(p)
            except Exception:
                missing.append(p.name)
                continue
            src.color = s.get("color", src.color)
            id_map[s["id"]] = src.id
        for rd in data.get("rows", []):
            pages = []
            for sid, idx, rot, w, h in rd.get("pages", []):
                if sid is None:
                    pages.append(PageRef(self._uid(), None, 0, rot, w, h))
                elif sid in id_map and idx < self.sources[id_map[sid]].page_count:
                    pages.append(PageRef(self._uid(), id_map[sid], idx, rot))
            self.rows.append(Row(self._uid("r"), self.unique_name(rd.get("name") or "Belge"), pages,
                                 int(rd.get("nup", 1))))
        self.undo_stack.clear()
        self.redo_stack.clear()
        return missing

    def clear(self):
        self.checkpoint()
        self.rows = []
        self.active = set()

    def close(self):
        for s in self.sources.values():
            try:
                s.doc.close()
            except Exception:
                pass
