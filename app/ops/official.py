"""51-52: Resmî yazışma dosyaları — UYAP belgesi (UDF) ve e-Yazışma Paketi (EYP).

UDF: içinde content.xml bulunan bir ZIP'tir. Yazı tek bir metin bloğunda durur; biçim bilgisi (paragraf, yazı tipi,
tablo, resim) bu metne konum (startOffset/length) ile bağlanır.
EYP: üst yazı, ekler ve üstveri (konu, sayı, dağıtım, imzalayan) taşıyan bir ZIP paketidir (OPC).

İkisinde de elektronik imza DOĞRULANMAZ; yalnızca içerik okunur. Kaynak dosya değiştirilmez.
"""
from __future__ import annotations

import base64
import html
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

import pymupdf as fitz

from .. import office
from ..core import Option, Tool, ToolError, register, safe_name, unique_path
from ..paths import FONT_FAMILIES, FONTS_DIR, match_family
from ..utils import IMAGE_EXTS, fix_text_maps

MAX_ENTRY = 600 * 1024 * 1024  # paket içindeki tek dosya için üst sınır (bozuk/kötü niyetli paketlere karşı)
A4 = (595.28, 841.89)


# ====================================================================== ortak: HTML → PDF (Office gerekmez)
def _font_css() -> str:
    """Windows yazı tiplerini HTML'de kullanılabilir yapar (Türkçe karakterler için gömülür)."""
    out = []
    for key, (_shown, _qt, files) in FONT_FAMILIES.items():
        for idx, style in ((0, ""), (1, "font-weight: bold;"), (2, "font-style: italic;"),
                           (3, "font-weight: bold; font-style: italic;")):
            if (FONTS_DIR / files[idx]).exists() and (idx == 0 or files[idx] != files[0]):
                out.append(f"@font-face {{font-family: {key}; src: url({files[idx]}); {style}}}")
    return "\n".join(out)


def story_pdf(body_html: str, dst: Path, size=A4, margins=(56, 56, 56, 56), css: str = ""):
    """Basit HTML'i sayfalara dökerek PDF yapar. margins: sol, üst, sağ, alt (punto)."""
    base = "body {font-family: times; font-size: 12pt;} p {margin: 0;} td {vertical-align: top;}"
    story = fitz.Story(html=body_html, user_css=_font_css() + "\n" + base + "\n" + css,
                       archive=fitz.Archive(str(FONTS_DIR)))
    box = fitz.Rect(0, 0, size[0], size[1])
    where = fitz.Rect(margins[0], margins[1], size[0] - margins[2], size[1] - margins[3])
    buf = io.BytesIO()
    writer = fitz.DocumentWriter(buf)
    more, guard = 1, 0
    while more and guard < 3000:
        dev = writer.begin_page(box)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
        guard += 1
    writer.close()
    doc = fitz.open("pdf", buf.getvalue())
    try:
        try:
            doc.subset_fonts()
        except Exception:
            pass
        fix_text_maps(doc)
        doc.save(str(dst), garbage=3, deflate=True)
    finally:
        doc.close()


def _esc(text: str) -> str:
    t = html.escape(text, quote=False).replace("\t", "\u00a0\u00a0\u00a0\u00a0")
    return re.sub(r"  +", lambda m: " " + "\u00a0" * (len(m.group(0)) - 1), t)


# ====================================================================== UDF
@dataclass
class Run:
    text: str = ""
    family: str = "Times New Roman"
    size: float = 12.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    color: str = ""  # "#RRGGBB" ya da boş (siyah)
    image: bytes | None = None
    width: float = 0.0
    height: float = 0.0


@dataclass
class Para:
    runs: list[Run] = field(default_factory=list)
    align: int = 0  # 0 sol, 1 orta, 2 sağ, 3 iki yana
    left: float = 0.0
    right: float = 0.0
    first: float = 0.0
    before: float = 0.0
    after: float = 0.0
    spacing: float = 0.0  # ek satır aralığı oranı (0.5 → 1,5 satır)

    def text(self) -> str:
        return "".join(r.text for r in self.runs)


@dataclass
class Table:
    rows: list[list[list[Para]]] = field(default_factory=list)
    widths: list[float] = field(default_factory=list)
    border: bool = True


@dataclass
class UdfDoc:
    body: list = field(default_factory=list)
    header: list = field(default_factory=list)
    footer: list = field(default_factory=list)
    size: tuple[float, float] = A4
    margins: tuple[float, float, float, float] = (70.87, 70.87, 70.87, 70.87)  # sol, üst, sağ, alt
    signed: bool = False
    plain: bool = False  # biçim okunamadı, yalnızca düz metin

    def text(self) -> str:
        out = []

        def walk(blocks):
            for b in blocks:
                if isinstance(b, Table):
                    for row in b.rows:
                        out.append("\t".join(" ".join(p.text() for p in cell).strip() for cell in row))
                else:
                    out.append(b.text())

        walk(self.header)
        walk(self.body)
        walk(self.footer)
        return "\n".join(out).rstrip() + "\n"


def _f(v, default: float = 0.0) -> float:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return default


def _b(v) -> bool:
    return str(v).strip().lower() == "true"


def _java_color(v) -> str:
    """Java'nın işaretli ARGB tam sayısını #RRGGBB yapar. Siyah ve çok koyu griler boş döner (varsayılan)."""
    try:
        n = int(str(v)) & 0xFFFFFF
    except (TypeError, ValueError):
        return ""
    return "" if n in (0x000000, 0x333333) else f"#{n:06X}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _roman(n: int) -> str:
    out = ""
    for val, sym in ((1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
                     (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= val:
            out += sym
            n -= val
    return out


def _number_label(kind: str, n: int) -> str:
    k = (kind or "").upper()
    if "ROMAN" in k:
        s = _roman(n)
        s = s.lower() if "SMALL" in k else s
    elif "CHAR" in k or "LETTER" in k:
        s = chr(ord("a") + (n - 1) % 26)
        s = s if "SMALL" in k else s.upper()
    else:
        s = str(n)
    return s + (") " if "PARENTHESIS" in k or "BRACKET" in k else ". ")


class _UdfParser:
    def __init__(self, root: ET.Element):
        self.root = root
        node = next((c for c in root if _local(c.tag) == "content"), None)
        self.text = (node.text or "") if node is not None else ""
        self.u16 = self.text.encode("utf-16-le")  # konumlar Java (UTF-16) birimiyle verilir
        self.styles: dict[str, dict] = {}
        for st in root.iter():
            if _local(st.tag) == "style" and st.get("name"):
                self.styles[st.get("name")] = dict(st.attrib)
        self.counters: dict[tuple, int] = {}

    def piece(self, el: ET.Element) -> str:
        off, ln = int(_f(el.get("startOffset"), -1)), int(_f(el.get("length"), 0))
        if off < 0 or ln <= 0:
            return ""
        return self.u16[2 * off: 2 * (off + ln)].decode("utf-16-le", "replace")

    def _attr(self, el: ET.Element, parent: ET.Element | None, key: str, default=None):
        if el.get(key) is not None:
            return el.get(key)
        for src in (el, parent):
            if src is not None:
                st = self.styles.get(src.get("resolver") or src.get("style") or "")
                if st and st.get(key) is not None:
                    return st.get(key)
        return default

    def run(self, el: ET.Element, parent: ET.Element | None) -> Run:
        return Run(text=self.piece(el),
                   family=str(self._attr(el, parent, "family", "Times New Roman")),
                   size=max(4.0, min(96.0, _f(self._attr(el, parent, "size", 12), 12.0))),
                   bold=_b(self._attr(el, parent, "bold", "false")),
                   italic=_b(self._attr(el, parent, "italic", "false")),
                   underline=_b(self._attr(el, parent, "underline", "false")),
                   strike=_b(self._attr(el, parent, "strikethrough", "false")),
                   color=_java_color(self._attr(el, parent, "foreground", "")))

    def para(self, el: ET.Element) -> Para:
        p = Para(align=int(_f(el.get("Alignment"), 0)) if 0 <= _f(el.get("Alignment"), 0) <= 3 else 0,
                 left=_f(el.get("LeftIndent")), right=_f(el.get("RightIndent")), first=_f(el.get("FirstLineIndent")),
                 before=_f(el.get("SpaceAbove", el.get("SpaceBefore"))),
                 after=_f(el.get("SpaceBelow", el.get("SpaceAfter"))), spacing=_f(el.get("LineSpacing")))
        level = int(_f(el.get("ListLevel"), 0))
        prefix = ""
        if _b(el.get("Numbered")):
            key = (el.get("ListId", ""), level)
            self.counters[key] = self.counters.get(key, 0) + 1
            prefix = _number_label(el.get("NumberType", ""), self.counters[key])
        elif _b(el.get("Bulleted")):
            prefix = "•\u00a0"
        if prefix:
            p.left += 18.0 * (level + 1)
            p.first -= 18.0
        for ch in el:
            tag = _local(ch.tag)
            if tag == "image":
                data = None
                try:
                    data = base64.b64decode(ch.get("imageData", ""), validate=False)
                except Exception:
                    pass
                if data:
                    p.runs.append(Run(image=data, width=_f(ch.get("width")), height=_f(ch.get("height"))))
            elif tag == "tab":
                r = self.run(ch, el)
                r.text = "\t" * max(1, len(r.text) or 1)
                p.runs.append(r)
            elif ch.get("startOffset") is not None:  # content, field, space ve bilinmeyen metin parçaları
                r = self.run(ch, el)
                if r.text:
                    p.runs.append(r)
        # paragraf sonu işareti son parçanın içindedir
        for r in reversed(p.runs):
            if r.image is None:
                r.text = r.text.rstrip("\r\n")
                break
        if prefix:
            first = next((r for r in p.runs if r.image is None), None)
            base = first or Run()
            p.runs.insert(0, Run(text=prefix, family=base.family, size=base.size, bold=base.bold, color=base.color))
        return p

    def table(self, el: ET.Element) -> Table:
        t = Table(border="none" not in (el.get("border", "") or "").lower())
        t.widths = [_f(x) for x in re.split(r"[,;]", el.get("columnSpans", "") or "") if x.strip()]
        for row in el:
            if _local(row.tag) != "row":
                continue
            cells = []
            for cell in row:
                if _local(cell.tag) == "cell":
                    cells.append([b for b in self.blocks(cell) if isinstance(b, Para)] or [Para()])
            if cells:
                t.rows.append(cells)
        return t

    def blocks(self, el: ET.Element) -> list:
        out = []
        for ch in el:
            tag = _local(ch.tag)
            if tag == "paragraph":
                out.append(self.para(ch))
            elif tag == "table":
                tb = self.table(ch)
                if tb.rows:
                    out.append(tb)
        return out


def read_udf(path: Path) -> UdfDoc:
    """UDF dosyasını okur. Biçim çözülemezse düz metne düşer; hiç okunamazsa ToolError verir."""
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise ToolError("Bu dosya geçerli bir UDF değil (açılamadı).") from e
    with zf:
        names = {n.lower(): n for n in zf.namelist()}
        if "content.xml" not in names:
            raise ToolError("Bu dosya geçerli bir UDF değil (içinde content.xml yok).")
        info = zf.getinfo(names["content.xml"])
        if info.file_size > MAX_ENTRY:
            raise ToolError("UDF içeriği beklenmeyecek kadar büyük.")
        raw = zf.read(info)
        signed = any(n.endswith((".sgn", ".p7s", ".imz")) for n in names)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise ToolError("UDF içeriği okunamadı (bozuk olabilir).") from e
    ps = _UdfParser(root)
    doc = UdfDoc(signed=signed)
    fmt = next((e for e in root.iter() if _local(e.tag) == "pageFormat"), None)
    if fmt is not None:
        w, h = A4
        media = str(fmt.get("mediaSizeName", "1"))
        if media == "2":
            w, h = 841.89, 1190.55  # A3
        elif media == "3":
            w, h = 419.53, 595.28  # A5
        if str(fmt.get("paperOrientation", "1")) in ("0", "2"):  # Java: 0 yatay, 1 dikey, 2 ters yatay
            w, h = h, w
        doc.size = (w, h)

        def m(key):
            v = _f(fmt.get(key), 70.87)
            return v if 0 <= v <= 250 else 70.87

        doc.margins = (m("leftMargin"), m("topMargin"), m("rightMargin"), m("bottomMargin"))
    elements = next((e for e in root if _local(e.tag) == "elements"), None)
    if elements is not None:
        try:
            for ch in elements:
                tag = _local(ch.tag)
                if tag == "header":
                    doc.header = ps.blocks(ch)
                elif tag == "footer":
                    doc.footer = ps.blocks(ch)
            doc.body = ps.blocks(elements)
        except Exception:
            doc.body, doc.header, doc.footer = [], [], []
    got = sum(len(b.text()) for b in doc.body if isinstance(b, Para)) + sum(1 for b in doc.body if isinstance(b, Table))
    if not got:
        if not ps.text.strip():
            raise ToolError("UDF belgesinde yazı bulunamadı.")
        doc.plain = True
        doc.header, doc.footer = [], []
        doc.body = [Para(runs=[Run(text=line)]) for line in ps.text.replace("\r", "").split("\n")]
    return doc


# --- UDF → Word
def _docx_para(p, para: Para):
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    p.alignment = {0: WD_ALIGN_PARAGRAPH.LEFT, 1: WD_ALIGN_PARAGRAPH.CENTER, 2: WD_ALIGN_PARAGRAPH.RIGHT,
                   3: WD_ALIGN_PARAGRAPH.JUSTIFY}.get(para.align, WD_ALIGN_PARAGRAPH.LEFT)
    pf = p.paragraph_format
    pf.left_indent, pf.right_indent = Pt(para.left), Pt(para.right)
    pf.first_line_indent = Pt(para.first)
    pf.space_before, pf.space_after = Pt(max(0.0, para.before)), Pt(max(0.0, para.after))
    pf.line_spacing = 1.0 + max(0.0, min(3.0, para.spacing))
    for r in para.runs:
        if r.image is not None:
            try:
                kw = {}
                if r.width > 1 and r.height > 1:
                    kw = {"width": Pt(min(r.width, 520)), "height": Pt(r.height * min(r.width, 520) / r.width)}
                p.add_run().add_picture(io.BytesIO(r.image), **kw)
            except Exception:
                p.add_run("[resim okunamadı]")
            continue
        parts = r.text.split("\n")
        for i, part in enumerate(parts):
            run = p.add_run(part)
            if i < len(parts) - 1:
                run.add_break(WD_BREAK.LINE)
            f = run.font
            f.name = r.family
            rpr = run._element.get_or_add_rPr()
            fonts = rpr.find(qn("w:rFonts"))
            if fonts is not None:
                fonts.set(qn("w:cs"), r.family)
                fonts.set(qn("w:eastAsia"), r.family)
            f.size = Pt(r.size)
            f.bold, f.italic, f.underline, f.strike = r.bold, r.italic, r.underline, r.strike
            if r.color:
                f.color.rgb = RGBColor.from_string(r.color[1:])


def _docx_blocks(container, blocks: list, width: float):
    """container: belge, üst/alt bilgi ya da tablo hücresi."""
    from docx.shared import Pt
    first = True
    for b in blocks:
        if isinstance(b, Table):
            cols = max(len(r) for r in b.rows)
            try:
                tb = container.add_table(rows=len(b.rows), cols=cols)
            except TypeError:  # üst/alt bilgide genişlik zorunlu
                tb = container.add_table(len(b.rows), cols, Pt(width))
            if b.border:
                tb.style = "Table Grid"
            widths = b.widths[:cols] if len(b.widths) >= cols else []
            total = sum(widths) or 1.0
            for ri, row in enumerate(b.rows):
                for ci, cell in enumerate(row):
                    c = tb.cell(ri, ci)
                    if widths:
                        c.width = Pt(width * widths[ci] / total)
                    for k, para in enumerate(cell):
                        _docx_para(c.paragraphs[0] if k == 0 else c.add_paragraph(), para)
            first = False
            continue
        existing = getattr(container, "paragraphs", [])
        p = existing[0] if first and len(existing) == 1 and not existing[0].runs and not hasattr(container, "sections") \
            else container.add_paragraph()
        _docx_para(p, b)
        first = False


def udf_to_docx(doc: UdfDoc, dst: Path):
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.shared import Pt
    d = Document()
    normal = d.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.paragraph_format.space_after = Pt(0)
    sec = d.sections[0]
    sec.page_width, sec.page_height = Pt(doc.size[0]), Pt(doc.size[1])
    sec.orientation = WD_ORIENT.LANDSCAPE if doc.size[0] > doc.size[1] else WD_ORIENT.PORTRAIT
    sec.left_margin, sec.top_margin = Pt(doc.margins[0]), Pt(doc.margins[1])
    sec.right_margin, sec.bottom_margin = Pt(doc.margins[2]), Pt(doc.margins[3])
    width = doc.size[0] - doc.margins[0] - doc.margins[2]
    if doc.header:
        _docx_blocks(sec.header, doc.header, width)
    if doc.footer:
        _docx_blocks(sec.footer, doc.footer, width)
    _docx_blocks(d, doc.body, width)
    d.save(str(dst))


# --- UDF → HTML (Word yokken PDF için)
def _css_family(name: str) -> str:
    return match_family(name)[0]


def _html_para(para: Para) -> str:
    style = [f"text-align: {('left', 'center', 'right', 'justify')[para.align if 0 <= para.align <= 3 else 0]}",
             f"margin-left: {max(0.0, para.left):.1f}pt", f"margin-right: {max(0.0, para.right):.1f}pt",
             f"text-indent: {para.first:.1f}pt", f"margin-top: {max(0.0, para.before):.1f}pt",
             f"margin-bottom: {max(0.0, para.after):.1f}pt", f"line-height: {1.2 * (1 + max(0.0, min(3.0, para.spacing))):.2f}"]
    parts = []
    size = 12.0
    for r in para.runs:
        if r.image is not None:
            try:
                pix = fitz.Pixmap(r.image)
                png = pix.tobytes("png")
                w = min(r.width or pix.width * 0.75, 480)
                parts.append(f'<img src="data:image/png;base64,{base64.b64encode(png).decode()}" width="{w:.0f}">')
            except Exception:
                parts.append("[resim]")
            continue
        size = r.size
        css = [f"font-family: {_css_family(r.family)}", f"font-size: {r.size:g}pt"]
        if r.bold:
            css.append("font-weight: bold")
        if r.italic:
            css.append("font-style: italic")
        deco = [d for d, on in (("underline", r.underline), ("line-through", r.strike)) if on]
        if deco:
            css.append("text-decoration: " + " ".join(deco))
        if r.color:
            css.append(f"color: {r.color}")
        parts.append(f'<span style="{"; ".join(css)}">{_esc(r.text).replace(chr(10), "<br>")}</span>')
    body = "".join(parts) or f'<span style="font-size: {size:g}pt">&nbsp;</span>'
    return f'<p style="{"; ".join(style)}">{body}</p>'


def _html_blocks(blocks: list) -> str:
    out = []
    for b in blocks:
        if isinstance(b, Table):
            cols = max(len(r) for r in b.rows)
            widths = b.widths[:cols] if len(b.widths) >= cols else []
            total = sum(widths) or 1.0
            border = "border: 0.7pt solid #000;" if b.border else ""
            rows = []
            for row in b.rows:
                tds = []
                for ci, cell in enumerate(row):
                    w = f"width: {100 * widths[ci] / total:.1f}%;" if widths else ""
                    tds.append(f'<td style="{border} padding: 2pt 4pt; {w}">{"".join(_html_para(p) for p in cell)}</td>')
                rows.append("<tr>" + "".join(tds) + "</tr>")
            out.append(f'<table style="width: 100%; border-collapse: collapse; {border}">{"".join(rows)}</table>')
        else:
            out.append(_html_para(b))
    return "\n".join(out)


def udf_to_html(doc: UdfDoc) -> str:
    return _html_blocks(doc.header) + _html_blocks(doc.body) + _html_blocks(doc.footer)


def run_udf(job, src: Path):
    doc = read_udf(src)
    fmt = job["format"]
    outs = []
    if doc.plain:
        job.log("   • Biçim bilgisi okunamadı; yazı düz metin olarak aktarıldı.")
    if doc.signed:
        job.log("   • Belgede elektronik imza var. İmza çıktıya taşınmaz ve bu araçla doğrulanmaz.")
    if fmt == "txt":
        dst = job.out(src, "", ".txt")
        dst.write_text(doc.text(), encoding="utf-8-sig")
        return [dst]
    docx_path = None
    if fmt in ("docx", "both"):
        docx_path = job.out(src, "", ".docx")
        udf_to_docx(doc, docx_path)
        outs.append(docx_path)
        job.progress(0.4)
    if fmt in ("pdf", "both"):
        dst = job.out(src, "", ".pdf")
        engine = job["engine"]
        use_word = engine == "word" or (engine == "auto" and office.is_installed("word"))
        if use_word and not office.is_installed("word"):
            raise ToolError("Microsoft Word kurulu değil. 'PDF nasıl üretilsin' ayarını 'Dahili' yapın.")
        if use_word:
            tmp_docx = docx_path or (job.tmp() / (safe_name(src.stem) + ".docx"))
            if docx_path is None:
                udf_to_docx(doc, tmp_docx)
            job.progress(0.5, "Word ile PDF'ye çevriliyor…")
            office.word_to_pdf(job, tmp_docx, dst, bookmarks=False)
        else:
            job.progress(0.5, "PDF oluşturuluyor…")
            story_pdf(udf_to_html(doc), dst, doc.size, doc.margins)
        outs.append(dst)
    return outs


register(Tool(
    "udf_convert", "UYAP Belgesi (UDF) → PDF / Word", "official",
    "UYAP'tan indirilen .udf dosyalarını PDF, Word ya da düz metne çevirir; UYAP Editör kurmaya gerek kalmaz.", "⚖",
    (".udf",), run_udf, [
        Option("format", "Çıktı biçimi", "choice", "pdf",
               [("pdf", "PDF"), ("docx", "Word (DOCX) — düzenlenebilir"), ("both", "PDF + Word"),
                ("txt", "Düz metin (TXT)")]),
        Option("engine", "PDF nasıl üretilsin", "choice", "auto",
               [("auto", "Otomatik (Word kuruluysa Word, değilse dahili)"), ("word", "Microsoft Word ile"),
                ("builtin", "Dahili (Office gerekmez)")],
               show_if={"format": ("pdf", "both")},
               help="Word ile üretilen PDF'in sayfa düzeni genellikle daha doğrudur."),
    ], note="Sayfa düzeni UYAP Editör'dekiyle birebir aynı olmayabilir (satır ve sayfa sonları kayabilir). "
            "Elektronik imza doğrulanmaz.",
    keywords="uyap udf mahkeme dava dilekçe tebligat adalet icra avukat editör", number=51, start_text="Dönüştür"))


# ====================================================================== EYP
def _strip_ns(root: ET.Element) -> ET.Element:
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.rsplit("}", 1)[1]
    return root


def _txt(el: ET.Element | None, *path: str) -> str:
    for name in path:
        if el is None:
            return ""
        el = el.find(name)
    return (el.text or "").strip() if el is not None and el.text else ""


def _party(el: ET.Element | None) -> str:
    """Kurum / tüzel kişi / gerçek kişi adını döndürür (kimlik numarası alınmaz)."""
    if el is None:
        return ""
    for tag in ("KurumKurulus", "TuzelSahis"):
        node = el.find(tag)
        if node is not None:
            name = _txt(node, "Adi") or _txt(node, "Ad")
            if name:
                return name
    person = el.find("GercekSahis")
    node = person.find("Kisi") if person is not None else el.find("Kisi")
    if node is not None:
        parts = [_txt(node, "Unvan"), _txt(node, "OnEk"), _txt(node, "IlkAdi"), _txt(node, "IkinciAdi"),
                 _txt(node, "Soyadi")]
        name = " ".join(p for p in parts if p)
        duty = _txt(person, "Gorev") if person is not None else ""
        return f"{name} ({duty})" if name and duty else name
    return ""


def _date(s: str) -> str:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2}))?", s or "")
    if not m:
        return s or ""
    out = f"{m.group(3)}.{m.group(2)}.{m.group(1)}"
    return out + (f" {m.group(4)}:{m.group(5)}" if m.group(4) else "")


URGENCY = {"NRM": "Normal", "ACL": "Acele", "IVD": "İvedi", "GNL": "Günlüdür"}
SECURITY = {"YOK": "Tasnif dışı", "TSD": "Tasnif dışı", "HZO": "Hizmete özel", "OZL": "Özel", "GZL": "Gizli",
            "CGZ": "Çok gizli", "KSO": "Kişiye özel"}
ATTACH_KIND = {"DED": "Paketin içinde", "HRF": "Dış bağlantı", "FZK": "Fiziksel (pakette yok)"}


@dataclass
class EypInfo:
    subject: str = ""
    number: str = ""
    date: str = ""
    doc_id: str = ""
    security: str = ""
    creator: str = ""
    file_plan: str = ""
    verify_url: str = ""
    recipients: list[tuple[str, str, str]] = field(default_factory=list)  # ad, ivedilik, tür
    refs: list[str] = field(default_factory=list)
    attachments: list[dict] = field(default_factory=list)
    signers: list[tuple[str, str, str]] = field(default_factory=list)  # ad, makam/amaç, tarih
    letter: list[str] = field(default_factory=list)  # üst yazı dosya adları (paket içi)
    files: dict[str, str] = field(default_factory=dict)  # ek sıra anahtarı → paket içi ad
    extra: list[str] = field(default_factory=list)  # eşleşmeyen ek dosyaları
    has_signature: bool = False
    encrypted: bool = False


def read_eyp(zf: zipfile.ZipFile) -> EypInfo:
    info = EypInfo()
    names = [n for n in zf.namelist() if not n.endswith("/")]
    low = {n.lower(): n for n in names}

    def xml(*cands):
        for c in cands:
            n = low.get(c.lower())
            if n and zf.getinfo(n).file_size < 50 * 1024 * 1024:
                try:
                    return _strip_ns(ET.fromstring(zf.read(n)))
                except ET.ParseError:
                    return None
        return None

    ust = xml("Ustveri/Ustveri.xml")
    nihai = xml("NihaiUstveri/NihaiUstveri.xml")
    hedef = xml("BelgeHedef/BelgeHedef.xml")
    info.has_signature = any(n.lower().startswith(("imzalar/", "muhur/")) for n in names)
    info.encrypted = any("sifreli" in n.lower() for n in names) and ust is None
    info.letter = [n for n in names if n.lower().startswith("ustyazi/")]
    att_files = [n for n in names if n.lower().startswith("ekler/")]
    if ust is not None:
        info.subject = _txt(ust, "Konu")
        info.doc_id = _txt(ust, "BelgeId")
        info.number = _txt(ust, "BelgeNo")
        info.date = _date(_txt(ust, "Tarih"))
        info.security = SECURITY.get(_txt(ust, "GuvenlikKodu"), _txt(ust, "GuvenlikKodu"))
        info.creator = _party(ust.find("Olusturan"))
        sdp = ust.find("SdpBilgisi")
        if sdp is not None:
            ana = sdp.find("AnaSdp")
            info.file_plan = " ".join(x for x in (_txt(ana, "Kod"), _txt(ana, "Ad")) if x)
        info.verify_url = _txt(ust, "DogrulamaBilgisi", "DogrulamaAdresi")
        dag = ust.find("DagitimListesi")
        for d in (dag.findall("Dagitim") if dag is not None else []):
            name = _party(d)
            kind = {"GRG": "Gereği", "BLG": "Bilgi"}.get(_txt(d, "DagitimTuru"), _txt(d, "DagitimTuru"))
            if name:
                info.recipients.append((name, URGENCY.get(_txt(d, "Ivedilik"), _txt(d, "Ivedilik")), kind))
        ilg = ust.find("Ilgiler")
        if ilg is None:
            ilg = ust.find("IlgiListesi")
        for i in (list(ilg) if ilg is not None else []):
            if i.tag != "Ilgi":
                continue
            parts = [_txt(i, "Etiket") and _txt(i, "Etiket") + ")", _date(_txt(i, "Tarih")), _txt(i, "BelgeNo"),
                     _txt(i, "Ad") or _txt(i, "Aciklama")]
            line = " ".join(p for p in parts if p)
            if line:
                info.refs.append(line)
        ekler = ust.find("Ekler")
        used = set()
        for n_, e in enumerate(ekler.findall("Ek") if ekler is not None else [], 1):
            a = {"no": _txt(e, "SiraNo") or str(n_), "name": _txt(e, "Ad"), "file": _txt(e, "DosyaAdi"),
                 "kind": ATTACH_KIND.get(_txt(e, "Tur"), _txt(e, "Tur")), "note": _txt(e, "Aciklama"), "entry": ""}
            ozid = _txt(e, "OzId")
            for f in att_files:
                base = f.split("/", 1)[1]
                if f in used:
                    continue
                if (ozid and base.startswith(ozid)) or (a["file"] and (base == a["file"] or base.endswith("_" + a["file"]))):
                    a["entry"] = f
                    used.add(f)
                    break
            info.attachments.append(a)
        info.extra = [f for f in att_files if f not in used]
    else:
        info.extra = att_files
    if nihai is not None:
        info.number = _txt(nihai, "BelgeNo") or info.number
        info.date = _date(_txt(nihai, "Tarih")) or info.date
        imz = nihai.find("BelgeImzalar")
        for i in (imz.findall("Imza") if imz is not None else []):
            who = i.find("Imzalayan")
            person = " ".join(p for p in (_txt(who, "Kisi", "Unvan"), _txt(who, "Kisi", "IlkAdi"),
                                          _txt(who, "Kisi", "Soyadi")) if p) if who is not None else ""
            role = " — ".join(p for p in (_txt(i, "Makam") or (_txt(who, "Gorev") if who is not None else ""),
                                           _txt(i, "Amac")) if p)
            if person:
                info.signers.append((person, role, _date(_txt(i, "Tarih"))))
    if hedef is not None and not info.recipients:
        for h in hedef.iter("Hedef"):
            name = _party(h)
            if name:
                info.recipients.append((name, "", ""))
    return info


def eyp_info_html(info: EypInfo, source_name: str) -> str:
    def row(label, value):
        # etiket üstte, değer altta: tablo sütun genişlikleri her yerde aynı çıkmadığı için yığılı düzen
        if not value:
            return ""
        return (f'<p style="font-family: arial; font-size: 7.5pt; font-weight: bold; color: #7A8699; margin-top: 9pt;">'
                f'{html.escape(label)}</p><p style="font-family: arial; font-size: 10.5pt; line-height: 1.35;">{value}</p>')

    def lines(items):
        return "<br>".join(items)

    def extra(kind, urgency):  # olağan ivedilik ("Normal") yazılmaz; yalnızca Acele/İvedi/Günlüdür gösterilir
        parts = [x for x in (kind, urgency) if x and x != "Normal"]
        return f' <span style="color: #52627A;">({html.escape(", ".join(parts))})</span>' if parts else ""

    rec = lines(html.escape(n) + extra(k, u) for n, u, k in info.recipients)
    att = lines(f"{html.escape(a['no'])}. {html.escape(a['name'] or a['file'] or 'Ek')}"
                + (f' <span style="color: #52627A;">— {html.escape(a["kind"])}</span>' if a["kind"] and not a["entry"] else "")
                for a in info.attachments)
    sig = lines(html.escape(n) + (f' <span style="color: #52627A;">— {html.escape(r)}</span>' if r else "")
                + (f' <span style="color: #52627A;">({html.escape(t)})</span>' if t else "") for n, r, t in info.signers)
    verify = html.escape(info.verify_url)
    return f"""
<p style="font-family: arial; font-size: 17pt; font-weight: bold; margin-bottom: 2pt;">e-Yazışma Paketi Bilgisi</p>
<p style="font-family: arial; font-size: 9pt; color: #52627A; margin-bottom: 6pt;">{html.escape(source_name)}</p>
{row("KONU", "<b>" + html.escape(info.subject) + "</b>" if info.subject else "")}
{row("SAYI", html.escape(info.number))}
{row("TARİH", html.escape(info.date))}
{row("GÖNDEREN", html.escape(info.creator))}
{row("DAĞITIM", rec)}
{row("İLGİ", lines(html.escape(x) for x in info.refs))}
{row("EKLER", att)}
{row("İMZALAYAN", sig)}
{row("GİZLİLİK", html.escape(info.security))}
{row("DOSYA PLANI", html.escape(info.file_plan))}
{row("BELGE KİMLİĞİ", html.escape(info.doc_id))}
{row("DOĞRULAMA ADRESİ", verify)}
<p style="font-family: arial; font-size: 9pt; color: #52627A; margin-top: 18pt;">Bu sayfa, paketin içindeki üstveri
kayıtlarından Dosya Araçları tarafından üretilmiştir; resmî belgenin parçası değildir. Elektronik imza bu araçla
doğrulanmamıştır{"; belgeyi yukarıdaki doğrulama adresinden denetleyebilirsiniz" if verify else ""}.</p>
"""


def _read_entry(zf: zipfile.ZipFile, name: str) -> bytes:
    zi = zf.getinfo(name)
    if zi.file_size > MAX_ENTRY:
        raise ToolError(f"Paket içindeki dosya çok büyük: {Path(name).name}")
    return zf.read(zi)


def _clean_ext(name: str) -> str:
    ext = Path(name).suffix.lower()
    return ext if re.fullmatch(r"\.[a-z0-9]{1,8}", ext) else ""


def run_eyp(job, src: Path):
    try:
        zf = zipfile.ZipFile(src)
    except (zipfile.BadZipFile, OSError) as e:
        raise ToolError("Bu dosya geçerli bir e-Yazışma Paketi değil (açılamadı).") from e
    with zf:
        info = read_eyp(zf)
        if info.encrypted:
            raise ToolError("Bu paket şifreli (yalnızca alıcı kurumun anahtarıyla açılır).")
        if not info.letter and not info.attachments and not info.extra:
            raise ToolError("Pakette üst yazı ya da ek bulunamadı; geçerli bir e-Yazışma Paketi olmayabilir.")
        mode = job["mode"]
        want_info = bool(job["info_page"])
        base = safe_name(info.number.replace("/", "-")) if (job["name_by_number"] and info.number) else src.stem
        outs: list[Path] = []
        # paket içi dosyalar: (etiket, paket adı)
        items: list[tuple[str, str]] = []
        for k, n in enumerate(info.letter, 1):
            items.append(("Üst Yazı" if len(info.letter) == 1 else f"Üst Yazı {k}", n))
        for a in info.attachments:
            if a["entry"]:
                label = f"Ek {a['no']} - {Path(a['name'] or a['file'] or 'ek').stem}"
                items.append((safe_name(label, 110), a["entry"]))
        for k, n in enumerate(info.extra, 1):
            items.append((safe_name(f"Ek dosya {k} - {Path(n).stem}", 110), n))
        missing = [a for a in info.attachments if not a["entry"]]
        for a in missing:
            job.log(f"   • Ek {a['no']} pakette yok ({a['kind'] or 'tür belirtilmemiş'}): {a['name'] or a['file']}")
        job.log("   • Elektronik imza bu araçla doğrulanmaz." + (f" Doğrulama: {info.verify_url}" if info.verify_url else ""))

        info_pdf = None
        if want_info:
            info_pdf = job.tmp() / "bilgi.pdf"
            story_pdf(eyp_info_html(info, src.name), info_pdf, A4, (56, 56, 56, 56))

        if mode == "merged":
            dst = job.out(src, "", ".pdf", name=base)
            merged = fitz.open()
            skipped = []
            try:
                for i, (label, entry) in enumerate(items):
                    job.progress(0.1 + 0.8 * i / max(1, len(items)), label)
                    ext = _clean_ext(entry)
                    data = _read_entry(zf, entry)
                    try:
                        if ext == ".pdf":
                            part = fitz.open("pdf", data)
                        elif ext in IMAGE_EXTS:
                            img = fitz.open(stream=data, filetype=ext[1:])
                            part = fitz.open("pdf", img.convert_to_pdf())
                            img.close()
                        else:
                            skipped.append((label, entry))
                            continue
                        if part.needs_pass:
                            part.close()
                            skipped.append((label, entry))
                            continue
                        start = merged.page_count
                        merged.insert_pdf(part)
                        part.close()
                        merged.set_toc(merged.get_toc() + [[1, label, start + 1]])
                    except Exception:
                        skipped.append((label, entry))
                if info_pdf is not None:
                    part = fitz.open(str(info_pdf))
                    start = merged.page_count
                    merged.insert_pdf(part)
                    part.close()
                    merged.set_toc(merged.get_toc() + [[1, "Paket Bilgisi", start + 1]])
                if merged.page_count == 0:
                    raise ToolError("Pakette PDF'ye eklenebilecek içerik bulunamadı.")
                merged.save(str(dst), garbage=3, deflate=True)
            finally:
                merged.close()
            outs.append(dst)
            for label, entry in skipped:  # PDF olmayan ekler (Excel, Word…) yanına ayrı dosya olarak konur
                out = unique_path(dst.with_name(f"{dst.stem} - {label}{_clean_ext(entry)}"))
                out.write_bytes(_read_entry(zf, entry))
                outs.append(out)
                job.log(f"   • PDF olmadığı için ayrı kaydedildi: {out.name}")
            return outs

        if mode == "letter":
            if not info.letter:
                raise ToolError("Pakette üst yazı bulunamadı.")
            for k, n in enumerate(info.letter, 1):
                name = base if len(info.letter) == 1 else f"{base} ({k})"
                dst = job.out(src, "", _clean_ext(n) or ".pdf", name=name)
                dst.write_bytes(_read_entry(zf, n))
                outs.append(dst)
            return outs

        folder = job.out_folder(src, "") if base == src.stem else job.out_folder(src.with_name(base + ".x"), "")
        for i, (label, entry) in enumerate(items):
            job.progress(0.1 + 0.8 * i / max(1, len(items)), label)
            dst = unique_path(folder / f"{label}{_clean_ext(entry)}")
            dst.write_bytes(_read_entry(zf, entry))
            outs.append(dst)
        if info_pdf is not None:
            dst = unique_path(folder / "Paket Bilgisi.pdf")
            dst.write_bytes(info_pdf.read_bytes())
            outs.append(dst)
        return outs


register(Tool(
    "eyp_open", "e-Yazışma Paketi (EYP) Aç", "official",
    "EBYS'den gelen .eyp paketinin üst yazısını ve eklerini çıkarır; konu, sayı, dağıtım ve imza bilgilerini gösterir.",
    "🏛", (".eyp",), run_eyp, [
        Option("mode", "Ne yapılsın", "choice", "folder", [
            ("folder", "Üst yazı ve ekleri bir klasöre çıkar"),
            ("merged", "Üst yazı + ekler tek PDF olsun"),
            ("letter", "Yalnızca üst yazıyı çıkar"),
        ]),
        Option("info_page", "Paket bilgisi sayfası ekle", "bool", True, show_if={"mode": ("folder", "merged")},
               help="Konu, sayı, tarih, dağıtım, ekler ve imzalayanların tek sayfalık dökümü."),
        Option("name_by_number", "Çıktıya belge sayısını ad olarak ver", "bool", False,
               help="Kapalıysa paket dosyasının adı kullanılır."),
    ], note="Elektronik imza doğrulanmaz; belgeyi doğrulamak için üzerindeki doğrulama adresini kullanın. "
            "Şifreli paketler açılamaz.",
    keywords="eyp e-yazışma ebys resmi yazı üst yazı ek paket kep belgenet", number=52, start_text="Paketi aç"))
