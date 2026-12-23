"""PDF düzenleyicinin sahne öğeleri: çizim, durum (geri al/yinele, kopyala-yapıştır) ve PDF'e işleme.

Sahne birimi = PDF puntosu (görünen sayfa koordinatı). Öğeler sayfa öğesinin çocuğudur; konumları doğrudan
görünen sayfa koordinatıdır. Yazıda satır kırılımı Qt'de hesaplanır ve PDF'e satır satır aynı konuma yazılır;
böylece ekranda görünen ile kaydedilen aynıdır.
"""
from __future__ import annotations

import copy
import io
import math
from datetime import date
from functools import lru_cache

import pymupdf as fitz
from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import (QAbstractTextDocumentLayout, QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath,
                           QPainterPathStroker, QPalette, QPen, QPixmap, QPolygonF, QTextCursor, QTextDocument,
                           QTextOption)
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsTextItem

from ..paths import FONT_FAMILIES, font_variant
from ..utils import hex_to_rgb, vis_point, vis_rect
from . import icons, theme

S = 4.0  # yazı düzeni iç ölçeği: yazı tipi 4 kat büyük dizilir, çizerken küçültülür (kesirli punto için)
PAD_X, PAD_Y = 2.0, 1.0
HANDLE_PX = 8.0
ALIGN = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}

TEXT_DEFAULT = {"color": "#000000", "family": "arial", "size": 12.0, "bold": False, "italic": False,
                "underline": False, "align": "left", "opacity": 1.0}
DEFAULTS: dict[str, dict] = {
    "text": dict(TEXT_DEFAULT),
    "textedit": dict(TEXT_DEFAULT),
    "rect": {"color": "#D92D20", "fill": "", "width": 1.5, "opacity": 1.0},
    "ellipse": {"color": "#D92D20", "fill": "", "width": 1.5, "opacity": 1.0},
    "line": {"color": "#D92D20", "width": 1.5, "opacity": 1.0},
    "arrow": {"color": "#D92D20", "width": 1.5, "opacity": 1.0},
    "ink": {"color": "#1A3A8F", "width": 2.0, "opacity": 1.0},
    "highlight": {"color": "#FFE300"},
    "underline": {"color": "#D92D20"},
    "strike": {"color": "#D92D20"},
    "whiteout": {"color": "#FFFFFF"},
    "redact": {},
    "note": {"color": "#FFD54F", "text": ""},
    "stamp": {"color": "#D92D20", "opacity": 0.92, "text": "TASLAK", "sub": ""},
    "image": {"opacity": 1.0},
    "sign": {"opacity": 1.0},
}
# Her tür için özellik çubuğunda gösterilecek denetimler
PROP_KEYS = {
    "text": ("color", "font", "opacity"), "textedit": ("color", "font", "opacity"),
    "rect": ("color", "fill", "width", "opacity"), "ellipse": ("color", "fill", "width", "opacity"),
    "line": ("color", "width", "opacity"), "arrow": ("color", "width", "opacity"),
    "ink": ("color", "width", "opacity"), "highlight": ("color",), "underline": ("color",), "strike": ("color",),
    "whiteout": ("color",), "redact": (), "note": ("color",), "stamp": ("color", "opacity"),
    "image": ("opacity",), "sign": ("opacity",), "select": (),
}
STAMP_PRESETS = [("ASLI GİBİDİR", "#1A3A8F"), ("TASLAK", "#D92D20"), ("ONAYLANDI", "#1E7B34"), ("GİZLİ", "#D92D20"),
                 ("KOPYA", "#1A3A8F"), ("İPTAL", "#D92D20"), ("GÖRÜLDÜ", "#1A3A8F"), ("ACELE", "#D92D20"),
                 ("ÖRNEKTİR", "#52627A"), ("ÖDENDİ", "#1E7B34")]


# ------------------------------------------------------------------ yazı düzeni
def qt_font(props: dict, scale: float = S) -> QFont:
    fam = FONT_FAMILIES.get(props.get("family", "arial"), FONT_FAMILIES["arial"])[1]
    f = QFont(fam)
    f.setPixelSize(max(1, round(float(props.get("size", 12)) * scale)))
    f.setBold(bool(props.get("bold")))
    f.setItalic(bool(props.get("italic")))
    f.setKerning(False)  # PDF'e yazarken de karakter aralığı düzeltmesi yok: genişlikler eşleşsin
    f.setHintingPreference(QFont.PreferNoHinting)
    f.setStyleStrategy(QFont.PreferNoShaping)
    return f


def pdf_font_file(props: dict) -> str:
    return font_variant(props.get("family", "arial"), bool(props.get("bold")), bool(props.get("italic")))


@lru_cache(maxsize=48)
def pdf_font(path: str) -> fitz.Font:
    return fitz.Font(fontfile=path)


class TextLayout:
    """Yazıyı Qt ile dizer; hem ekrana çizer hem de PDF için satır konumlarını verir."""

    def __init__(self, text: str, props: dict, width: float | None = None):
        self.props = props
        self.doc = QTextDocument()
        self.doc.setDocumentMargin(0)
        self.doc.setDefaultFont(qt_font(props))
        opt = QTextOption()
        opt.setAlignment(ALIGN.get(props.get("align", "left"), Qt.AlignLeft))
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere if width else QTextOption.NoWrap)
        self.doc.setDefaultTextOption(opt)
        self.doc.setPlainText(text)
        if width:
            self.doc.setTextWidth(width * S)
        else:
            self.doc.setTextWidth(self.doc.idealWidth())
        self._size = self.doc.size()

    def size(self) -> tuple[float, float]:
        return self._size.width() / S, self._size.height() / S

    def lines(self) -> list[tuple[str, float, float, float]]:
        """[(satır yazısı, x, taban çizgisi y, genişlik)] — punto, kutunun iç sol üstüne göre."""
        out = []
        block = self.doc.begin()
        while block.isValid():
            lay = block.layout()
            bp = lay.position()
            text = block.text()
            for i in range(lay.lineCount()):
                ln = lay.lineAt(i)
                seg = text[ln.textStart():ln.textStart() + ln.textLength()].rstrip()
                nr = ln.naturalTextRect()
                out.append((seg, (bp.x() + nr.x()) / S, (bp.y() + ln.y() + ln.ascent()) / S,
                            ln.naturalTextWidth() / S))
            block = block.next()
        return out

    def first_ascent(self) -> float:
        ls = self.lines()
        return ls[0][2] if ls else float(self.props.get("size", 12)) * 0.9

    def draw(self, p: QPainter, x: float, y: float):
        col = QColor(self.props.get("color", "#000000"))
        p.save()
        p.setOpacity(p.opacity() * float(self.props.get("opacity", 1.0)))
        p.translate(x, y)
        p.save()
        p.scale(1 / S, 1 / S)
        ctx = QAbstractTextDocumentLayout.PaintContext()
        ctx.palette.setColor(QPalette.Text, col)
        self.doc.documentLayout().draw(p, ctx)
        p.restore()
        if self.props.get("underline"):
            size = float(self.props.get("size", 12))
            p.setPen(QPen(col, max(0.4, size * 0.06)))
            for seg, lx, base, w in self.lines():
                if seg.strip():
                    p.drawLine(QPointF(lx, base + size * 0.13), QPointF(lx + w, base + size * 0.13))
        p.restore()


def write_lines(page: fitz.Page, lines, props: dict):
    """Satırları görünen koordinatta (x, taban çizgisi) PDF'e yazar. Döndürülmüş sayfalarda da dik durur."""
    font = pdf_font(pdf_font_file(props))
    size = float(props.get("size", 12))
    rgb = hex_to_rgb(props.get("color", "#000000"))
    op = float(props.get("opacity", 1.0))
    lines = [ln for ln in lines if ln[0].strip()]
    if not lines:
        return
    if page.rotation == 0:
        tw = fitz.TextWriter(page.rect)
        for seg, x, base, _w in lines:
            tw.append(fitz.Point(x, base), seg, font=font, fontsize=size)
        tw.write_text(page, color=rgb, opacity=op)
    else:
        for seg, x, base, _w in lines:
            pt = vis_point(page, x, base)
            tw = fitz.TextWriter(page.rect)
            tw.append(pt, seg, font=font, fontsize=size)
            tw.write_text(page, color=rgb, opacity=op, morph=(pt, fitz.Matrix(page.rotation)))
    if props.get("underline"):
        sh = page.new_shape()
        for _seg, x, base, w in lines:
            y = base + size * 0.13
            sh.draw_line(vis_point(page, x, y), vis_point(page, x + w, y))
        sh.finish(color=rgb, width=max(0.4, size * 0.06), stroke_opacity=op)
        sh.commit()


# ------------------------------------------------------------------ damga
def _stamp_geo(props: dict, w: float, h: float) -> dict:
    bw = max(0.8, h * 0.05)
    has_sub = bool(props.get("sub"))
    return {"bw": bw, "inner": bw * 2.1, "inner_bw": max(0.4, bw * 0.4), "radius": h * 0.17,
            "main_size": h * (0.36 if has_sub else 0.44), "main_base": h * (0.49 if has_sub else 0.655),
            "sub_size": h * 0.19, "sub_base": h * 0.80, "max_w": w - h * 0.5}


def _stamp_font(size: float) -> QFont:
    f = QFont("Arial")
    f.setPixelSize(max(1, round(size * S)))
    f.setBold(True)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def stamp_size(props: dict) -> tuple[float, float]:
    """Yazıya göre damganın doğal boyutu (punto)."""
    h = 52.0 if props.get("sub") else 42.0
    g = _stamp_geo(props, 100, h)
    w_main = QFontMetricsF(_stamp_font(g["main_size"])).horizontalAdvance(props.get("text", "")) / S
    w_sub = QFontMetricsF(_stamp_font(g["sub_size"])).horizontalAdvance(props.get("sub", "")) / S
    return max(86.0, max(w_main, w_sub) + h * 0.85), h


def draw_stamp(p: QPainter, r: QRectF, props: dict):
    g = _stamp_geo(props, r.width(), r.height())
    col = QColor(props.get("color", "#D92D20"))
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(p.opacity() * float(props.get("opacity", 0.92)))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(col, g["bw"]))
    o = r.adjusted(g["bw"] / 2, g["bw"] / 2, -g["bw"] / 2, -g["bw"] / 2)
    p.drawRoundedRect(o, g["radius"], g["radius"])
    p.setPen(QPen(col, g["inner_bw"]))
    i = r.adjusted(g["inner"], g["inner"], -g["inner"], -g["inner"])
    ir = max(0.5, g["radius"] - g["inner"])
    p.drawRoundedRect(i, ir, ir)
    p.setPen(col)
    for key, size_key, base_key in (("text", "main_size", "main_base"), ("sub", "sub_size", "sub_base")):
        text = props.get(key, "")
        if not text:
            continue
        size = g[size_key]
        f = _stamp_font(size)
        tw = QFontMetricsF(f).horizontalAdvance(text) / S
        k = min(1.0, g["max_w"] / tw) if tw > 0 else 1.0
        p.save()
        p.translate(r.left() + r.width() / 2, r.top() + g[base_key])
        p.scale(k / S, k / S)
        p.setFont(f)
        p.drawText(QPointF(-tw * S / 2, 0), text)
        p.restore()
    p.restore()


def stamp_to_pdf(page: fitz.Page, r: fitz.Rect, props: dict):
    g = _stamp_geo(props, r.width, r.height)
    rgb = hex_to_rgb(props.get("color", "#D92D20"))
    op = float(props.get("opacity", 0.92))
    sh = page.new_shape()
    o = fitz.Rect(r.x0 + g["bw"] / 2, r.y0 + g["bw"] / 2, r.x1 - g["bw"] / 2, r.y1 - g["bw"] / 2)
    sh.draw_rect(vis_rect(page, o), radius=min(0.5, g["radius"] / max(1e-3, min(o.width, o.height))))
    sh.finish(color=rgb, width=g["bw"], stroke_opacity=op)
    i = fitz.Rect(r.x0 + g["inner"], r.y0 + g["inner"], r.x1 - g["inner"], r.y1 - g["inner"])
    if i.width > 2 and i.height > 2:
        ir = max(0.5, g["radius"] - g["inner"])
        sh.draw_rect(vis_rect(page, i), radius=min(0.5, ir / min(i.width, i.height)))
        sh.finish(color=rgb, width=g["inner_bw"], stroke_opacity=op)
    sh.commit()
    font = pdf_font(font_variant("arial", True, False))
    for key, size_key, base_key in (("text", "main_size", "main_base"), ("sub", "sub_size", "sub_base")):
        text = props.get(key, "")
        if not text:
            continue
        size = g[size_key]
        tw = font.text_length(text, fontsize=size)
        if tw > g["max_w"] > 0:
            size *= g["max_w"] / tw
            tw = g["max_w"]
        pt = vis_point(page, r.x0 + r.width / 2 - tw / 2, r.y0 + g[base_key])
        w = fitz.TextWriter(page.rect)
        w.append(pt, text, font=font, fontsize=size)
        if page.rotation:
            w.write_text(page, color=rgb, opacity=op, morph=(pt, fitz.Matrix(page.rotation)))
        else:
            w.write_text(page, color=rgb, opacity=op)


def today_text() -> str:
    return date.today().strftime("%d.%m.%Y")


# ------------------------------------------------------------------ sayfa
class PageItem(QGraphicsRectItem):
    def __init__(self, index: int, w: float, h: float):
        super().__init__(0, 0, w, h)
        self.index = index
        self.setBrush(QBrush(QColor("#FFFFFF")))
        self.setPen(QPen(QColor("#B9BFCB"), 0))
        self.pix = QGraphicsPixmapItem(self)
        self.pix.setZValue(-1000)
        self.pix.setTransformationMode(Qt.SmoothTransformation)
        self.scale_rendered = 0.0

    def edit_items(self) -> list:
        return [c for c in self.childItems() if isinstance(c, EdItem)]


# ------------------------------------------------------------------ öğeler
class EdItem(QGraphicsItem):
    """Düzenleyici öğelerinin ortak davranışı."""

    def __init__(self, kind: str, props: dict):
        super().__init__()
        self.kind = kind
        self.props = props
        self.setFlags(QGraphicsItem.ItemIsMovable | QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)

    # --- yardımcılar
    def editor(self):
        sc = self.scene()
        return getattr(sc, "editor", None) if sc else None

    def zoom(self) -> float:
        sc = self.scene()
        views = sc.views() if sc else []
        return max(0.05, views[0].transform().m11()) if views else 1.0

    def hs(self) -> float:
        return HANDLE_PX / self.zoom()

    def select_mode(self) -> bool:
        ed = self.editor()
        return ed is None or ed.tool == "select"

    def zoom_changed(self):
        self.prepareGeometryChange()
        self.update()

    # --- durum
    def state(self) -> dict:
        raise NotImplementedError

    def set_state(self, st: dict):
        raise NotImplementedError

    def to_dict(self) -> dict:
        d = self.state()
        d["kind"] = self.kind
        return d

    def attach(self, page: PageItem):
        self.setParentItem(page)

    def detach(self):
        sc = self.scene()
        if sc is not None:
            sc.removeItem(self)

    def offset(self, dx: float, dy: float):
        self.setPos(self.pos() + QPointF(dx, dy))

    def page_bounds(self) -> QRectF:
        return self.mapRectToParent(self.core_rect())

    def core_rect(self) -> QRectF:
        return self.boundingRect()

    def apply(self, page: fitz.Page):
        raise NotImplementedError

    # tutamaçlar (boyutlandırma noktaları): olmayan türlerde boş
    def handle_hit(self, pos: QPointF):
        return None

    def begin_handle(self, i):
        pass

    def drag_handle(self, pos: QPointF, shift: bool = False):
        pass

    def end_handle(self):
        pass

    def _draw_handle(self, p: QPainter, c: QPointF, round_: bool = False):
        h = self.hs()
        p.setRenderHint(QPainter.Antialiasing, round_)
        p.setPen(QPen(QColor(theme.C["accent"]), 0))
        p.setBrush(QColor("#FFFFFF"))
        r = QRectF(c.x() - h / 2, c.y() - h / 2, h, h)
        if round_:
            p.drawEllipse(r)
        else:
            p.drawRect(r)


HANDLES = [(0, 0), (.5, 0), (1, 0), (0, .5), (1, .5), (0, 1), (.5, 1), (1, 1)]
HANDLE_CURSORS = [Qt.SizeFDiagCursor, Qt.SizeVerCursor, Qt.SizeBDiagCursor, Qt.SizeHorCursor, Qt.SizeHorCursor,
                  Qt.SizeBDiagCursor, Qt.SizeVerCursor, Qt.SizeFDiagCursor]


class InlineEdit(QGraphicsTextItem):
    """Sayfanın üstünde, yerinde yazı yazma kutusu."""

    def __init__(self, owner: "BoxItem"):
        super().__init__(owner)
        self.owner = owner
        self._done = False
        self.setScale(1 / S)
        self.setPos(PAD_X, PAD_Y)
        self.document().setDocumentMargin(0)
        self.setFont(qt_font(owner.props))
        self.setDefaultTextColor(QColor(owner.props.get("color", "#000000")))
        opt = self.document().defaultTextOption()
        opt.setAlignment(ALIGN.get(owner.props.get("align", "left"), Qt.AlignLeft))
        self.document().setDefaultTextOption(opt)
        self.setPlainText(owner.props.get("text", ""))
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setFlag(QGraphicsItem.ItemIsFocusable, True)
        self.apply_width()
        self.document().contentsChanged.connect(self._changed)

    def apply_width(self):
        o = self.owner
        if o.props.get("auto_width", True):
            self.setTextWidth(-1)
            avail = o.available_width()
            if self.document().idealWidth() / S > avail:
                self.setTextWidth(avail * S)
        else:
            self.setTextWidth(max(10.0, o._w - 2 * PAD_X) * S)
        w = self.document().idealWidth() / S if self.textWidth() < 0 else self.textWidth() / S
        o.set_size(max(14.0, w) + 2 * PAD_X, self.document().size().height() / S + 2 * PAD_Y, keep_layout=True)

    def _changed(self):
        self.apply_width()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.finish(cancel=True)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & Qt.ControlModifier:
            self.finish()
            return
        super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        if not self._done and e.reason() != Qt.PopupFocusReason:
            self.finish()

    def finish(self, cancel: bool = False):
        if self._done:
            return
        self._done = True
        text = self.toPlainText()
        owner = self.owner
        sc = self.scene()
        if sc is not None:
            sc.removeItem(self)
        self.deleteLater()
        owner.end_edit(text, cancel)


class BoxItem(EdItem):
    """Dikdörtgen tabanlı öğe: yazı, mevcut yazı değişikliği, resim, imza, damga, şekil, vurgu, beyazlatma,
    karartma, not."""
    MIN = 6.0

    def __init__(self, kind: str, rect: QRectF, props: dict):
        super().__init__(kind, props)
        self._w = max(1.0, rect.width())
        self._h = max(1.0, rect.height())
        self.setPos(rect.topLeft())
        self._drag = None
        self._pix: QPixmap | None = None
        self._layout: TextLayout | None = None
        self._inline: InlineEdit | None = None
        self._edit_before: dict | None = None
        self.editing = False
        self.is_new = False
        self.cover: QGraphicsRectItem | None = None
        if kind in ("image", "sign"):
            self._pix = QPixmap(props.get("path", ""))
        if kind == "note":
            self.setToolTip(props.get("text", ""))
        if kind == "textedit":
            self._make_cover()

    # --- geometri
    def rect(self) -> QRectF:
        return QRectF(0, 0, self._w, self._h)

    def core_rect(self) -> QRectF:
        return self.rect()

    def set_size(self, w: float, h: float, keep_layout: bool = False):
        self.prepareGeometryChange()
        self._w, self._h = max(1.0, w), max(1.0, h)
        if not keep_layout:
            self._layout = None
        self.update()

    def boundingRect(self) -> QRectF:
        m = self.hs() + float(self.props.get("width", 0)) + 2
        return self.rect().adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        m = self.hs() * 0.7 if self.isSelected() else max(1.0, 3 / self.zoom())
        path.addRect(self.rect().adjusted(-m, -m, m, m))
        return path

    def available_width(self) -> float:
        parent = self.parentItem()
        if isinstance(parent, QGraphicsRectItem):
            return max(40.0, parent.rect().width() - self.pos().x() - 2 * PAD_X - 4)
        return 400.0

    def handle_ids(self):
        k = self.kind
        if k == "note" or self.editing:
            return ()
        if k in ("text", "textedit"):
            return (3, 4)
        if k in ("image", "sign", "stamp"):
            return (0, 2, 5, 7)
        return range(8)

    def handle_at(self, pos: QPointF):
        if not self.isSelected():
            return None
        h = self.hs() * 0.85
        for i in self.handle_ids():
            fx, fy = HANDLES[i]
            if abs(pos.x() - fx * self._w) <= h and abs(pos.y() - fy * self._h) <= h:
                return i
        return None

    # --- mevcut yazının üstünü örten katman
    def _make_cover(self):
        r = self.props.get("orig")
        if not r:
            return
        self.cover = QGraphicsRectItem(QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1]))
        self.cover.setPen(QPen(Qt.NoPen))
        self.cover.setBrush(QColor(self.props.get("cover", "#FFFFFF")))
        self.cover.setZValue(-500)

    def attach(self, page: PageItem):
        if self.cover is not None:
            self.cover.setParentItem(page)
        self.setParentItem(page)

    def detach(self):
        sc = self.scene()
        if self.cover is not None and self.cover.scene() is not None:
            self.cover.scene().removeItem(self.cover)
        if sc is not None:
            sc.removeItem(self)

    def redact_rect(self) -> fitz.Rect:
        """Silinecek eski yazının alanı: komşu satırlara dokunmasın diye dikeyde daraltılır."""
        x0, y0, x1, y1 = self.props["orig"]
        h = y1 - y0
        return fitz.Rect(x0 - 0.5, y0 + h * 0.22, x1 + 0.5, y1 - h * 0.22)

    # --- yazı
    def text_layout(self) -> TextLayout:
        if self._layout is None:
            auto = self.props.get("auto_width", True)
            width = None if auto else max(10.0, self._w - 2 * PAD_X)
            lay = TextLayout(self.props.get("text", ""), self.props, width)
            if auto and lay.size()[0] > self.available_width():
                lay = TextLayout(self.props.get("text", ""), self.props, self.available_width())
            self._layout = lay
        return self._layout

    def fit_text(self):
        """Kutuyu yazıya göre boyutlandırır (genişlik sabitse yalnızca yükseklik)."""
        self._layout = None
        lay = self.text_layout()
        w, h = lay.size()
        if self.props.get("auto_width", True):
            self.set_size(max(14.0, w) + 2 * PAD_X, h + 2 * PAD_Y, keep_layout=True)
        else:
            self.set_size(self._w, h + 2 * PAD_Y, keep_layout=True)
        anchor = self.props.get("anchor")
        if self.kind == "textedit" and anchor and not self.props.get("free"):
            self.setPos(anchor[0] - PAD_X, anchor[1] - lay.first_ascent() - PAD_Y)

    def start_edit(self, select_all: bool = False):
        if self.editing or self.kind not in ("text", "textedit"):
            return
        self._edit_before = self.state()
        self.editing = True
        self._inline = InlineEdit(self)
        ed = self.editor()
        if ed is not None:
            ed.editing_item = self
        sc = self.scene()
        if sc is not None:
            for v in sc.views():
                v.setFocus(Qt.OtherFocusReason)
            sc.setFocusItem(self._inline, Qt.OtherFocusReason)
        cur = self._inline.textCursor()
        if select_all:
            cur.select(QTextCursor.Document)
        else:
            cur.movePosition(QTextCursor.End)
        self._inline.setTextCursor(cur)
        self.update()

    def end_edit(self, text: str, cancel: bool):
        self.editing = False
        self._inline = None
        before = self._edit_before or self.state()
        self._edit_before = None
        if cancel:
            self.set_state(before)
        else:
            self.props["text"] = text.replace("\t", "    ").rstrip("\n")
            self.props.pop("deleted", None)
            self.fit_text()
        ed = self.editor()
        if ed is not None:
            ed.editing_item = None
            ed.text_edit_finished(self, before, cancel)
        self.update()

    # --- fare
    def hoverMoveEvent(self, e):
        if self.select_mode():
            i = self.handle_at(e.pos())
            self.setCursor(HANDLE_CURSORS[i] if i is not None else Qt.SizeAllCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(e)

    # Tutamaçla boyutlandırmayı görünüm yönetir (seçili öğenin tutamacı, üstteki başka öğelerden önce gelir).
    def handle_hit(self, pos: QPointF):
        return self.handle_at(pos)

    def begin_handle(self, i):
        self._drag = (i, QRectF(self.pos().x(), self.pos().y(), self._w, self._h))

    def end_handle(self):
        self._drag = None

    def drag_handle(self, pos: QPointF, shift: bool = False):
        if self._drag is None:
            return
        i, start = self._drag
        fx, fy = HANDLES[i]
        p = self.mapToParent(pos)
        r = QRectF(start)
        if self.kind in ("image", "sign", "stamp"):
            aspect = start.width() / max(1e-6, start.height())
            ax = start.right() if fx == 0 else start.left()
            ay = start.bottom() if fy == 0 else start.top()
            w = max(self.MIN * 2, abs(p.x() - ax), abs(p.y() - ay) * aspect)
            h = w / aspect
            r = QRectF(ax - w if fx == 0 else ax, ay - h if fy == 0 else ay, w, h)
        else:
            if fx == 0:
                r.setLeft(min(p.x(), r.right() - self.MIN))
            elif fx == 1:
                r.setRight(max(p.x(), r.left() + self.MIN))
            if fy == 0:
                r.setTop(min(p.y(), r.bottom() - self.MIN))
            elif fy == 1:
                r.setBottom(max(p.y(), r.top() + self.MIN))
        self.setPos(r.topLeft())
        if self.kind in ("text", "textedit"):
            self.props["auto_width"] = False
            if fx == 0:
                self.props["free"] = True
            self.set_size(max(20.0, r.width()), self._h)
            self.fit_text()
        else:
            self.set_size(r.width(), r.height())

    def mouseDoubleClickEvent(self, e):
        if not self.select_mode():
            return
        if self.kind in ("text", "textedit"):
            self.start_edit()
            return
        if self.kind == "note":
            ed = self.editor()
            if ed is not None:
                ed.edit_note(self)
            return
        super().mouseDoubleClickEvent(e)

    # --- durum
    def state(self) -> dict:
        return {"rect": [self.pos().x(), self.pos().y(), self._w, self._h], "props": copy.deepcopy(self.props),
                "z": self.zValue()}

    def set_state(self, st: dict):
        x, y, w, h = st["rect"]
        self.props.clear()
        self.props.update(copy.deepcopy(st["props"]))
        self.setPos(x, y)
        self.set_size(w, h)
        self.setZValue(st.get("z", 0))
        if self.kind == "note":
            self.setToolTip(self.props.get("text", ""))
        if self.kind in ("image", "sign") and self._pix is None:
            self._pix = QPixmap(self.props.get("path", ""))

    # --- çizim
    def paint(self, p: QPainter, opt, widget=None):
        r = self.rect()
        k = self.kind
        pr = self.props
        col = QColor(pr.get("color", "#000000"))
        op = float(pr.get("opacity", 1.0))
        if k in ("text", "textedit"):
            if not self.editing and pr.get("text"):
                self.text_layout().draw(p, PAD_X, PAD_Y)
        elif k in ("image", "sign") and self._pix is not None and not self._pix.isNull():
            p.save()
            p.setOpacity(op)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(r, self._pix, QRectF(self._pix.rect()))
            p.restore()
        elif k == "stamp":
            draw_stamp(p, r, pr)
        elif k in ("rect", "ellipse"):
            p.save()
            p.setOpacity(op)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(col, float(pr.get("width", 1.5)), Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin))
            p.setBrush(QColor(pr["fill"]) if pr.get("fill") else Qt.NoBrush)
            (p.drawRect if k == "rect" else p.drawEllipse)(r)
            p.restore()
        elif k == "highlight":
            c = QColor(col)
            c.setAlpha(100)
            p.fillRect(r, c)
        elif k == "whiteout":
            p.fillRect(r, col)
            if self.isSelected() or col.lightness() > 245:
                p.setPen(QPen(QColor("#B9BFCB"), 0, Qt.DotLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(r)
        elif k == "redact":
            p.fillRect(r, QColor("#000000"))
            p.setPen(QPen(QColor("#E5533D"), 0, Qt.DashLine))
            p.drawRect(r)
        elif k == "note":
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setBrush(col)
            p.setPen(QPen(col.darker(160), 0.8))
            p.drawRoundedRect(r, 3, 3)
            ic = icons.pixmap("menu", col.darker(260).name(), 32)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(r.adjusted(2, 2, -2, -2), ic, QRectF(0, 0, ic.width(), ic.height()))
            p.restore()
        if self.isSelected() or self.editing:
            p.setRenderHint(QPainter.Antialiasing, False)
            p.setPen(QPen(QColor(theme.C["accent"]), 0, Qt.DashLine if not self.editing else Qt.SolidLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            for i in self.handle_ids():
                fx, fy = HANDLES[i]
                self._draw_handle(p, QPointF(fx * self._w, fy * self._h))

    # --- PDF
    def pdf_rect(self) -> fitz.Rect:
        x, y = self.pos().x(), self.pos().y()
        return fitz.Rect(x, y, x + self._w, y + self._h)

    def apply(self, page: fitz.Page):
        k = self.kind
        pr = self.props
        r = self.pdf_rect()
        col = hex_to_rgb(pr.get("color", "#000000"))
        op = float(pr.get("opacity", 1.0))
        if k in ("text", "textedit"):
            if not pr.get("text"):
                return
            lines = [(seg, r.x0 + PAD_X + lx, r.y0 + PAD_Y + base, w) for seg, lx, base, w in self.text_layout().lines()]
            write_lines(page, lines, pr)
        elif k in ("image", "sign"):
            insert_image(page, r, pr.get("path", ""), op)
        elif k == "stamp":
            stamp_to_pdf(page, r, pr)
        elif k in ("rect", "ellipse"):
            fill = hex_to_rgb(pr["fill"]) if pr.get("fill") else None
            fn = page.draw_rect if k == "rect" else page.draw_oval
            fn(vis_rect(page, r), color=col, fill=fill, width=float(pr.get("width", 1.5)),
               stroke_opacity=op, fill_opacity=op)
        elif k == "highlight":
            a = page.add_rect_annot(vis_rect(page, r))
            a.set_colors(stroke=col, fill=col)
            a.set_border(width=0)
            a.set_opacity(0.4)
            a.set_blendmode(fitz.PDF_BM_Multiply)
            a.update()
        elif k == "whiteout":
            page.draw_rect(vis_rect(page, r), color=None, fill=col, width=0)
        elif k == "note":
            a = page.add_text_annot(vis_point(page, r.x0, r.y0), pr.get("text", ""), icon="Note")
            a.set_colors(stroke=col)
            a.update()


def insert_image(page: fitz.Page, r: fitz.Rect, path: str, opacity: float = 1.0):
    if not path:
        return
    if opacity >= 0.995:
        page.insert_image(vis_rect(page, r), filename=path, keep_proportion=False, rotate=page.rotation)
        return
    from PIL import Image
    img = Image.open(path).convert("RGBA")
    img.putalpha(img.getchannel("A").point(lambda v: int(v * opacity)))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    page.insert_image(vis_rect(page, r), stream=buf.getvalue(), keep_proportion=False, rotate=page.rotation)


class LineItem(EdItem):
    def __init__(self, kind: str, p1: QPointF, p2: QPointF, props: dict):
        super().__init__(kind, props)
        self.p1, self.p2 = QPointF(p1), QPointF(p2)
        self._drag = None

    def line(self) -> QLineF:
        return QLineF(self.p1, self.p2)

    def set_points(self, p1: QPointF, p2: QPointF):
        self.prepareGeometryChange()
        self.p1, self.p2 = QPointF(p1), QPointF(p2)
        self.update()

    def head(self) -> list[QPointF]:
        ln = self.line()
        ang = math.atan2(ln.dy(), ln.dx())
        size = 6 + float(self.props.get("width", 1.5)) * 3
        p2 = self.p2
        return [QPointF(p2.x() - size * math.cos(ang - 0.45), p2.y() - size * math.sin(ang - 0.45)), p2,
                QPointF(p2.x() - size * math.cos(ang + 0.45), p2.y() - size * math.sin(ang + 0.45))]

    def core_rect(self) -> QRectF:
        return QRectF(self.p1, self.p2).normalized()

    def boundingRect(self) -> QRectF:
        m = 8 + float(self.props.get("width", 1.5)) * 3 + self.hs()
        return self.core_rect().adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        path = QPainterPath(self.p1)
        path.lineTo(self.p2)
        st = QPainterPathStroker()
        st.setWidth(max(float(self.props.get("width", 1.5)), 8 / self.zoom()))
        out = st.createStroke(path)
        if self.isSelected():
            h = self.hs()
            for c in (self.p1, self.p2):
                out.addEllipse(c, h, h)
        return out

    def _handle_at(self, pos: QPointF):
        if not self.isSelected():
            return None
        h = self.hs()
        for i, c in enumerate((self.p1, self.p2)):
            if QLineF(pos, c).length() <= h:
                return i
        return None

    def hoverMoveEvent(self, e):
        if self.select_mode():
            self.setCursor(Qt.CrossCursor if self._handle_at(e.pos()) is not None else Qt.SizeAllCursor)
        else:
            self.unsetCursor()
        super().hoverMoveEvent(e)

    def handle_hit(self, pos: QPointF):
        return self._handle_at(pos)

    def begin_handle(self, i):
        self._drag = i

    def end_handle(self):
        self._drag = None

    def drag_handle(self, pos: QPointF, shift: bool = False):
        if self._drag is None:
            return
        other = self.p2 if self._drag == 0 else self.p1
        if shift:
            pos = snap_angle(other, pos)
        if self._drag == 0:
            self.set_points(pos, self.p2)
        else:
            self.set_points(self.p1, pos)

    def state(self) -> dict:
        return {"pos": [self.pos().x(), self.pos().y()], "p1": [self.p1.x(), self.p1.y()],
                "p2": [self.p2.x(), self.p2.y()], "props": copy.deepcopy(self.props), "z": self.zValue()}

    def set_state(self, st: dict):
        self.props.clear()
        self.props.update(copy.deepcopy(st["props"]))
        self.setPos(*st["pos"])
        self.set_points(QPointF(*st["p1"]), QPointF(*st["p2"]))
        self.setZValue(st.get("z", 0))

    def paint(self, p: QPainter, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        col = QColor(self.props.get("color", "#000000"))
        p.save()
        p.setOpacity(float(self.props.get("opacity", 1.0)))
        pen = QPen(col, float(self.props.get("width", 1.5)), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.drawLine(self.line())
        if self.kind == "arrow":
            p.setBrush(col)
            p.drawPolygon(QPolygonF(self.head()))
        p.restore()
        if self.isSelected():
            p.setPen(QPen(QColor(theme.C["accent"]), 0, Qt.DashLine))
            p.drawLine(self.line())
            for c in (self.p1, self.p2):
                self._draw_handle(p, c, round_=True)

    def apply(self, page: fitz.Page):
        off = self.pos()
        col = hex_to_rgb(self.props.get("color", "#000000"))
        op = float(self.props.get("opacity", 1.0))
        width = float(self.props.get("width", 1.5))
        a = vis_point(page, self.p1.x() + off.x(), self.p1.y() + off.y())
        b = vis_point(page, self.p2.x() + off.x(), self.p2.y() + off.y())
        sh = page.new_shape()
        sh.draw_line(a, b)
        sh.finish(color=col, width=width, lineCap=1, stroke_opacity=op)
        if self.kind == "arrow":
            pts = [vis_point(page, q.x() + off.x(), q.y() + off.y()) for q in self.head()]
            sh.draw_polyline(pts)
            sh.finish(color=col, fill=col, width=width, closePath=True, lineJoin=1, stroke_opacity=op, fill_opacity=op)
        sh.commit()


def snap_angle(origin: QPointF, pos: QPointF) -> QPointF:
    """Shift ile çizerken açıyı 45 derecenin katlarına sabitler."""
    dx, dy = pos.x() - origin.x(), pos.y() - origin.y()
    length = math.hypot(dx, dy)
    ang = round(math.atan2(dy, dx) / (math.pi / 4)) * (math.pi / 4)
    return QPointF(origin.x() + length * math.cos(ang), origin.y() + length * math.sin(ang))


class InkItem(EdItem):
    def __init__(self, points: list[QPointF], props: dict):
        super().__init__("ink", props)
        self.points = [QPointF(q) for q in points]
        self._path = QPainterPath()
        self._rebuild()

    def _rebuild(self):
        self.prepareGeometryChange()
        self._path = QPainterPath()
        if self.points:
            self._path.moveTo(self.points[0])
            for q in self.points[1:]:
                self._path.lineTo(q)

    def add(self, pt: QPointF):
        if self.points and QLineF(self.points[-1], pt).length() < 0.6:
            return
        self.points.append(QPointF(pt))
        self.prepareGeometryChange()
        if len(self.points) == 1:
            self._path.moveTo(pt)
        else:
            self._path.lineTo(pt)
        self.update()

    def core_rect(self) -> QRectF:
        return self._path.boundingRect()

    def boundingRect(self) -> QRectF:
        m = float(self.props.get("width", 2)) + 3
        return self._path.boundingRect().adjusted(-m, -m, m, m)

    def shape(self) -> QPainterPath:
        st = QPainterPathStroker()
        st.setWidth(max(float(self.props.get("width", 2)), 8 / self.zoom()))
        return st.createStroke(self._path)

    def state(self) -> dict:
        return {"pos": [self.pos().x(), self.pos().y()], "points": tuple((q.x(), q.y()) for q in self.points),
                "props": copy.deepcopy(self.props), "z": self.zValue()}

    def set_state(self, st: dict):
        self.props.clear()
        self.props.update(copy.deepcopy(st["props"]))
        self.setPos(*st["pos"])
        self.points = [QPointF(x, y) for x, y in st["points"]]
        self._rebuild()
        self.setZValue(st.get("z", 0))
        self.update()

    def paint(self, p: QPainter, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        p.save()
        p.setOpacity(float(self.props.get("opacity", 1.0)))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(self.props.get("color", "#000000")), float(self.props.get("width", 2)), Qt.SolidLine,
                      Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(self._path)
        p.restore()
        if self.isSelected():
            p.setPen(QPen(QColor(theme.C["accent"]), 0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(self._path.boundingRect())

    def apply(self, page: fitz.Page):
        if len(self.points) < 2:
            return
        off = self.pos()
        pts = [vis_point(page, q.x() + off.x(), q.y() + off.y()) for q in self.points]
        sh = page.new_shape()
        sh.draw_polyline(pts)
        sh.finish(color=hex_to_rgb(self.props.get("color", "#000000")), width=float(self.props.get("width", 2)),
                  closePath=False, lineCap=1, lineJoin=1, stroke_opacity=float(self.props.get("opacity", 1.0)))
        sh.commit()


class MarkupItem(EdItem):
    """Yazıyı izleyen işaret: vurgu, altı çizili, üstü çizili. PDF'e gerçek açıklama (annotation) olarak yazılır."""

    def __init__(self, kind: str, rects: list[QRectF], props: dict):
        super().__init__(kind, props)
        self.rects = [QRectF(r) for r in rects]
        self.setFlag(QGraphicsItem.ItemIsMovable, False)

    def core_rect(self) -> QRectF:
        out = QRectF()
        for r in self.rects:
            out = out.united(r)
        return out

    def boundingRect(self) -> QRectF:
        return self.core_rect().adjusted(-2, -2, 2, 2)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        for r in self.rects:
            path.addRect(r)
        return path

    def offset(self, dx: float, dy: float):
        self.prepareGeometryChange()
        self.rects = [r.translated(dx, dy) for r in self.rects]

    def state(self) -> dict:
        return {"rects": [[r.x(), r.y(), r.width(), r.height()] for r in self.rects],
                "props": copy.deepcopy(self.props), "z": self.zValue()}

    def set_state(self, st: dict):
        self.prepareGeometryChange()
        self.props.clear()
        self.props.update(copy.deepcopy(st["props"]))
        self.rects = [QRectF(*r) for r in st["rects"]]
        self.setZValue(st.get("z", 0))
        self.update()

    def paint(self, p: QPainter, opt, widget=None):
        col = QColor(self.props.get("color", "#FFE300"))
        for r in self.rects:
            if self.kind == "highlight":
                c = QColor(col)
                c.setAlpha(105)
                p.fillRect(r, c)
            else:
                y = r.bottom() - r.height() * 0.08 if self.kind == "underline" else r.center().y() + r.height() * 0.06
                p.setPen(QPen(col, max(0.6, r.height() * 0.07)))
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        if self.isSelected():
            p.setPen(QPen(QColor(theme.C["accent"]), 0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for r in self.rects:
                p.drawRect(r)

    def apply(self, page: fitz.Page):
        # dörtgenin köşe sırası okuma yönünü belirtir: önce görünen dikdörtgen, sonra sayfa döndürmesi
        m = page.derotation_matrix
        quads = [fitz.Rect(r.left(), r.top(), r.right(), r.bottom()).quad * m for r in self.rects]
        if not quads:
            return
        fn = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot,
              "strike": page.add_strikeout_annot}[self.kind]
        a = fn(quads)
        a.set_colors(stroke=hex_to_rgb(self.props.get("color", "#FFE300")))
        a.update()


def make_item(d: dict) -> EdItem:
    """to_dict() çıktısından yeni öğe üretir (yapıştır, çoğalt)."""
    kind = d["kind"]
    props = copy.deepcopy(d["props"])
    if "rects" in d:
        it = MarkupItem(kind, [QRectF(*r) for r in d["rects"]], props)
    elif kind in ("line", "arrow"):
        it = LineItem(kind, QPointF(*d["p1"]), QPointF(*d["p2"]), props)
        it.setPos(*d["pos"])
    elif kind == "ink":
        it = InkItem([QPointF(x, y) for x, y in d["points"]], props)
        it.setPos(*d["pos"])
    else:
        it = BoxItem(kind, QRectF(*d["rect"]), props)
    it.setZValue(d.get("z", 0))
    return it


def apply_items(page: fitz.Page, items: list[EdItem]):
    """Bir sayfanın öğelerini PDF'e işler: önce silme/karartma, sonra çizimler (alttan üste)."""
    edits = [it for it in items if it.kind == "textedit"]
    if edits:
        for it in edits:
            page.add_redact_annot(vis_rect(page, it.redact_rect()), fill=False, cross_out=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    reds = [it for it in items if it.kind == "redact"]
    if reds:
        for it in reds:
            page.add_redact_annot(vis_rect(page, it.pdf_rect()), fill=(0, 0, 0), cross_out=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
    order = {id(it): n for n, it in enumerate(items)}
    for it in sorted(items, key=lambda i: (i.zValue(), order[id(i)])):
        if it.kind != "redact":
            it.apply(page)
