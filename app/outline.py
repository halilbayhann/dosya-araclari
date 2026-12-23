"""PDF yer imlerinin (içindekiler) arayüzden bağımsız çekirdeği: okuma, başlıkları otomatik bulma, kaydetme."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pymupdf as fitz

from .utils import open_pdf

MAX_LEVELS = 3


def read_toc(doc: fitz.Document) -> list[dict]:
    """[{level, title, page (1'den), dest}] — dest: özgün hedef bilgisi (sayfa değişmezse aynen korunur)."""
    out = []
    try:
        toc = doc.get_toc(simple=False)
    except Exception:
        toc = []
    for item in toc:
        level, title, page = item[0], item[1], item[2]
        dest = item[3] if len(item) > 3 and isinstance(item[3], dict) else None
        out.append({"level": max(1, int(level)), "title": str(title).strip() or "(adsız)",
                    "page": int(page), "dest": dest, "orig_page": int(page)})
    return out


def normalize(items: list[dict], page_count: int) -> list[dict]:
    """Geçerli bir sıradüzen üretir: ilk öğe 1. düzey, düzey en fazla bir basamak artar, sayfa aralık içinde."""
    out, prev = [], 0
    for it in items:
        title = re.sub(r"\s+", " ", str(it.get("title", ""))).strip()
        if not title:
            continue
        level = max(1, min(int(it.get("level", 1)), prev + 1))
        page = max(1, min(int(it.get("page", 1) or 1), page_count))
        out.append(dict(it, level=level, title=title, page=page))
        prev = level
    return out


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\u00a0", " ").replace("\u00ad", "-")).strip()


def detect_headings(doc: fitz.Document, max_items: int = 400) -> list[dict]:
    """Yazı boyutuna ve kalınlığına bakarak başlıkları bulur.

    Gövde yazısından belirgin biçimde büyük (ya da aynı boyda ama kalın ve kısa) satırlar başlık sayılır.
    Çoğu sayfada yinelenen satırlar (üst/alt bilgi) ve yalnızca rakamdan oluşanlar atlanır."""
    sizes: Counter = Counter()
    lines: list[tuple[int, float, bool, str, float]] = []  # sayfa, boyut, kalın, yazı, y
    for pno in range(doc.page_count):
        page = doc[pno]
        try:
            data = page.get_text("dict")
        except Exception:
            continue
        m = page.rotation_matrix
        for block in data.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = _clean("".join(s["text"] for s in line["spans"]))
                if not text:
                    continue
                chars = sum(len(s["text"]) for s in spans)
                size = round(sum(s["size"] * len(s["text"]) for s in spans) / chars * 2) / 2
                bold = all(bool(s["flags"] & 16) or "bold" in s["font"].lower() for s in spans)
                sizes[size] += chars
                y = (fitz.Rect(line["bbox"]) * m).y0
                lines.append((pno, size, bold, text, y))
    if not lines:
        return []
    body = sizes.most_common(1)[0][0]
    repeats = Counter(t for _p, _s, _b, t, _y in lines)
    limit = max(3, doc.page_count // 2)
    cands = []
    for pno, size, bold, text, y in lines:
        if len(text) < 3 or len(text) > 140 or not re.search(r"[^\W\d_]", text):
            continue
        if doc.page_count > 3 and repeats[text] >= limit:
            continue
        bigger = size >= body * 1.15
        strong = bold and size >= body and len(text) <= 90 and not text.endswith((".", ",", ";", ":")) \
            and (text == text.upper() or re.match(r"^(\d+(\.\d+)*[.)]?|[IVXLC]+[.)]|[A-ZÇĞİÖŞÜ][.)])\s+\S", text)
                 or size > body)
        if bigger or strong:
            cands.append((pno, size, bold, text, y))
    if not cands:
        return []
    # düzeyler: önce boyut, eşit boyutta kalın olan üstte
    ranks = sorted({(s, b) for _p, s, b, _t, _y in cands}, reverse=True)[:MAX_LEVELS]
    level_of = {rk: i + 1 for i, rk in enumerate(ranks)}
    out = []
    for pno, size, bold, text, y in cands:
        level = level_of.get((size, bold), MAX_LEVELS)
        # art arda gelen aynı düzeyli satırlar tek başlığın devamı olabilir (iki satıra bölünmüş başlık)
        if out and out[-1]["page"] == pno + 1 and out[-1]["level"] == level and 0 < y - out[-1]["_y"] < size * 1.9 \
                and len(out[-1]["title"]) + len(text) < 160:
            out[-1]["title"] += " " + text
            out[-1]["_y"] = y
            continue
        out.append({"level": level, "title": text, "page": pno + 1, "dest": None, "orig_page": 0, "_y": y, "y": y})
        if len(out) >= max_items:
            break
    for it in out:
        it.pop("_y", None)
    return normalize(out, doc.page_count)


def to_toc(items: list[dict], doc: fitz.Document) -> list[list]:
    """PyMuPDF'in beklediği listeyi üretir. Özgün hedef, sayfası değişmemişse korunur (sayfa içi konum kaybolmaz)."""
    toc = []
    for it in normalize(items, doc.page_count):
        row = [it["level"], it["title"], it["page"]]
        dest = it.get("dest")
        if dest and it.get("orig_page") == it["page"] and dest.get("kind") == fitz.LINK_GOTO:
            row.append(dest)
        elif it.get("y") is not None:
            page = doc[it["page"] - 1]
            # başlığın biraz üstü görünsün; hedef döndürülmemiş sayfa koordinatındadır
            pt = fitz.Point(0, max(0.0, float(it["y"]) - 12)) * page.derotation_matrix
            row.append({"kind": fitz.LINK_GOTO, "page": it["page"] - 1, "to": pt, "zoom": 0})
        toc.append(row)
    return toc


def save_with_toc(src: Path, dst: Path, items: list[dict]) -> int:
    """Kaynağı değiştirmeden, verilen yer imleriyle yeni bir PDF yazar. Yazılan yer imi sayısını döndürür."""
    doc = open_pdf(src)
    try:
        toc = to_toc(items, doc)
        doc.set_toc(toc)
        doc.save(str(dst), garbage=3, deflate=True)
        return len(toc)
    finally:
        doc.close()
