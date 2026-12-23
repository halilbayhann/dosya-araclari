"""17-26: Birleştirme, bölme, sayfa silme/çıkarma/döndürme/ekleme, kırpma, N-up, boş sayfa temizleme."""
from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
from PIL import ImageOps

from ..core import Option, Tool, ToolError, register, safe_name
from ..utils import (IMAGE_EXTS, MM, PAGE_SIZES, PAGE_SIZE_CHOICES, PDF_EXTS, image_to_bytes, has_alpha,
                     load_image, open_pdf, parse_page_groups, parse_pages, render_page, save_pdf, upright_copy,
                     vis_rect)

PAGES_ALL = Option("pages", "Sayfalar", "pages", "", placeholder="Boş = tümü · ör: 1-3, 5, tek, çift, 8-son")


def image_page(doc: fitz.Document, path: Path, fit_to: tuple[float, float] | None = None):
    """Resmi yeni bir sayfa olarak ekler (EXIF yönü uygulanır)."""
    img = load_image(path)
    data = image_to_bytes(img, "PNG") if has_alpha(img) else image_to_bytes(img, "JPEG", 93)
    if fit_to:
        w, h = fit_to
        if (img.width > img.height) != (w > h):
            w, h = h, w
    else:
        dpi = img.info.get("dpi", (96, 96))[0] or 96
        w, h = img.width * 72 / dpi, img.height * 72 / dpi
    page = doc.new_page(width=w, height=h)
    page.insert_image(page.rect, stream=data, keep_proportion=True)
    return page


# ------------------------------------------------------------------ 17 Birleştir
def run_merge(job):
    out = fitz.open()
    toc: list[list] = []
    n = len(job.files)
    for i, f in enumerate(job.files):
        job.progress(i / n, f.name)
        start = out.page_count
        if f.suffix.lower() in PDF_EXTS:
            src = open_pdf(f)
            out.insert_pdf(src)
            src_toc = src.get_toc(simple=True)
            count = src.page_count
            src.close()
        else:
            image_page(out, f, PAGE_SIZES["A4"] if job["image_a4"] else None)
            src_toc, count = [], 1
        if job["bookmarks"]:
            toc.append([1, f.stem, start + 1])
            toc.extend([lvl + 1, title, pg + start] for lvl, title, pg in src_toc if pg > 0)
        else:
            toc.extend([lvl, title, pg + start] for lvl, title, pg in src_toc if pg > 0)
        if job["blank_after_odd"] and count % 2 == 1 and i < n - 1:
            last = out[-1].rect
            out.new_page(width=last.width, height=last.height)
    if toc:
        try:
            out.set_toc(toc)
        except Exception:
            try:
                out.set_toc([t for t in toc if t[0] == 1])
            except Exception:
                pass
    name = (job["output_name"] or "").strip() or f"{job.files[0].stem}_birlesik"
    dst = job.out(job.files[0], "", ".pdf", name=name)
    save_pdf(out, dst)
    job.log(f"   {n} dosya, toplam {out.page_count} sayfa birleştirildi.")
    out.close()
    return [dst]


register(Tool(
    "merge", "PDF Birleştir", "pages", "Birden fazla PDF'yi (ve resmi) istediğiniz sırayla tek PDF'de toplar.", "🧩",
    PDF_EXTS + IMAGE_EXTS, run_merge, [
        Option("output_name", "Yeni dosyanın adı", "text", "", placeholder="Boş = ilk dosyanın adı + _birlesik"),
        Option("bookmarks", "Her dosya için yer imi ekle", "bool", True,
               help="PDF okuyucunun yan panelinde dosyalar arasında hızlı geçiş sağlar."),
        Option("blank_after_odd", "Çift taraflı baskı için tek sayfa sayılı dosyalardan sonra boş sayfa ekle", "bool", False),
        Option("image_a4", "Resimleri A4 sayfaya yerleştir", "bool", True),
    ], batch=False, min_files=2, keywords="birleştir merge tek dosya", number=17,
    note="Dosyaları listede sürükleyerek ya da ↑ ↓ düğmeleriyle sıralayın."))


# ------------------------------------------------------------------ 18 Böl
def _write_group(doc, pages: list[int], dst: Path):
    new = fitz.open()
    run_start = prev = None
    for p in pages + [None]:
        if p is not None and prev is not None and p == prev + 1:
            prev = p
            continue
        if run_start is not None:
            new.insert_pdf(doc, from_page=run_start, to_page=prev)
        run_start = prev = p
    save_pdf(new, dst)
    new.close()


def _label(pages: list[int]) -> str:
    if len(pages) == 1:
        return str(pages[0] + 1)
    if pages == list(range(pages[0], pages[-1] + 1)):
        return f"{pages[0] + 1}-{pages[-1] + 1}"
    return f"{pages[0] + 1}-{pages[-1] + 1}_secili"


def run_split(job, src: Path):
    doc = open_pdf(src)
    n = doc.page_count
    mode = job["mode"]
    names: list[str] | None = None
    if mode == "each":
        groups = [[i] for i in range(n)]
    elif mode == "ranges":
        if not (job["ranges"] or "").strip():
            raise ToolError("Aralıkları yazın. Örnek: 1-3, 4-10, 11-son")
        groups = parse_page_groups(job["ranges"], n)
    elif mode == "every":
        k = max(1, int(job["every"]))
        groups = [list(range(i, min(i + k, n))) for i in range(0, n, k)]
    elif mode == "size":
        limit = float(job["size_mb"]) * 1024 * 1024
        sizes = []
        for p in range(n):
            job.progress(p / n * 0.5, f"Sayfa boyutları ölçülüyor {p + 1}/{n}")
            t = fitz.open()
            t.insert_pdf(doc, from_page=p, to_page=p)
            sizes.append(len(t.tobytes(garbage=3, deflate=True)))
            t.close()
        groups, cur, acc = [], [], 0
        for p, s in enumerate(sizes):
            if cur and acc + s > limit:
                groups.append(cur)
                cur, acc = [], 0
            cur.append(p)
            acc += s
        if cur:
            groups.append(cur)
    else:  # bookmarks
        toc = [t for t in doc.get_toc(simple=True) if t[0] <= int(job["level"]) and t[2] > 0]
        if not toc:
            raise ToolError("Bu PDF'te yer imi yok; başka bir bölme yöntemi seçin.")
        starts = sorted({t[2] - 1 for t in toc})
        titles = {}
        for t in toc:
            titles.setdefault(t[2] - 1, t[1])
        if starts[0] != 0:
            starts.insert(0, 0)
            titles[0] = "Baslangic"
        groups, names = [], []
        for i, s in enumerate(starts):
            e = starts[i + 1] if i + 1 < len(starts) else n
            groups.append(list(range(s, e)))
            names.append(f"{i + 1:02d}_{safe_name(titles.get(s, str(s + 1)), 60)}")
    if len(groups) < 2 and mode != "ranges":
        raise ToolError("Belge bu ayarlarla bölünecek kadar uzun değil.")
    folder = job.out_folder(src, "_parcalar")
    for i, g in enumerate(groups):
        job.progress(0.5 + i / len(groups) * 0.5 if mode == "size" else i / len(groups), f"Parça {i + 1}/{len(groups)}")
        name = names[i] if names else f"{src.stem}_{_label(g)}"
        _write_group(doc, g, job.out(src, "", ".pdf", name=name, folder=folder))
    doc.close()
    job.log(f"   {len(groups)} parçaya bölündü → {folder.name}")
    return [folder]


register(Tool(
    "split", "PDF Böl", "pages", "PDF'yi sayfa sayfa, aralıklara, eşit parçalara, boyuta ya da yer imlerine göre böler.",
    "✂️", PDF_EXTS, run_split, [
        Option("mode", "Bölme şekli", "choice", "ranges", [
            ("ranges", "Belirttiğim aralıklara göre"), ("each", "Her sayfa ayrı dosya"),
            ("every", "Her N sayfada bir"), ("size", "Dosya boyutuna göre"), ("bookmarks", "Yer imlerine (bölümlere) göre")]),
        Option("ranges", "Aralıklar", "pages", "", placeholder="ör: 1-3, 4-10, 11-son  (her biri ayrı dosya)",
               show_if={"mode": "ranges"}),
        Option("every", "Kaç sayfada bir", "int", 2, minimum=1, maximum=10000, suffix=" sayfa", show_if={"mode": "every"}),
        Option("size_mb", "Parça başına en fazla", "float", 5, minimum=0.1, maximum=2000, step=0.5, suffix=" MB",
               show_if={"mode": "size"}),
        Option("level", "Yer imi seviyesi", "choice", 1, [(1, "Yalnızca ana bölümler"), (2, "Alt bölümler dahil")],
               show_if={"mode": "bookmarks"}),
    ], keywords="böl ayır parçala split", number=18))


# ------------------------------------------------------------------ 19 Sayfa sil
def run_delete(job, src: Path):
    doc = open_pdf(src)
    if not (job["pages"] or "").strip():
        raise ToolError("Silinecek sayfaları yazın. Örnek: 2, 5-7, son")
    pages = parse_pages(job["pages"], doc.page_count)
    if len(pages) >= doc.page_count:
        raise ToolError("Tüm sayfalar silinemez; en az bir sayfa kalmalı.")
    doc.delete_pages(sorted(pages))
    dst = job.out(src, "_duzenlenmis", ".pdf")
    save_pdf(doc, dst)
    job.log(f"   {len(pages)} sayfa silindi, {doc.page_count} sayfa kaldı.")
    doc.close()
    return [dst]


register(Tool(
    "delete_pages", "Sayfa Sil", "pages", "İstemediğiniz sayfaları PDF'ten kaldırır.", "🗑️", PDF_EXTS, run_delete, [
        Option("pages", "Silinecek sayfalar", "pages", "", placeholder="ör: 2, 5-7, son, çift"),
    ], keywords="sil kaldır sayfa", number=19))


# ------------------------------------------------------------------ 20 Sayfa çıkar
def run_extract(job, src: Path):
    doc = open_pdf(src)
    if not (job["pages"] or "").strip():
        raise ToolError("Çıkarılacak sayfaları yazın. Örnek: 1-3, 7")
    pages = parse_pages(job["pages"], doc.page_count)
    outs = []
    if job["separate"]:
        folder = job.out_folder(src, "_sayfalar") if len(pages) > 1 else None
        for p in pages:
            dst = job.out(src, "", ".pdf", name=f"{src.stem}_sayfa-{p + 1}", folder=folder)
            _write_group(doc, [p], dst)
            if not folder:
                outs.append(dst)
        if folder:
            outs.append(folder)
    else:
        dst = job.out(src, "_secilen-sayfalar", ".pdf")
        new = fitz.open()
        for p in pages:
            new.insert_pdf(doc, from_page=p, to_page=p)
        save_pdf(new, dst)
        new.close()
        outs.append(dst)
    doc.close()
    return outs


register(Tool(
    "extract_pages", "Sayfa Çıkar", "pages", "Seçtiğiniz sayfaları yeni bir PDF olarak kaydeder.", "📑", PDF_EXTS,
    run_extract, [
        Option("pages", "Çıkarılacak sayfalar", "pages", "", placeholder="ör: 1-3, 7, 10-son (yazdığınız sırayla)"),
        Option("separate", "Her sayfayı ayrı dosya yap", "bool", False),
    ], keywords="çıkar ayır seç sayfa", number=20))


# ------------------------------------------------------------------ 22 Döndür
def run_rotate(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    angle = int(job["angle"])
    for p in pages:
        page = doc[p]
        page.set_rotation((page.rotation + angle) % 360)
    dst = job.out(src, "_dondurulmus", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    return [dst]


register(Tool(
    "rotate", "PDF Döndür", "pages", "Sayfaları 90°, 180° ya da 270° döndürür; tümünü ya da seçtiklerinizi.", "🔄",
    PDF_EXTS, run_rotate, [
        Option("angle", "Yön", "choice", 90, [(90, "Sağa 90°"), (270, "Sola 90°"), (180, "Ters (180°)")]),
        PAGES_ALL,
    ], keywords="döndür çevir yan ters", number=22))


# ------------------------------------------------------------------ 23 Sayfa ekle
def run_insert(job, src: Path):
    doc = open_pdf(src)
    n = doc.page_count
    where = job["position"]
    if where == "start":
        at = 0
    elif where == "end":
        at = n
    else:
        after = int(job["after"])
        if after < 1 or after > n:
            raise ToolError(f"Sayfa numarası 1 ile {n} arasında olmalı.")
        at = after
    ref = doc[min(at, n - 1)].rect
    what = job["what"]
    added = 0
    if what == "blank":
        size = (ref.width, ref.height) if job["blank_size"] == "same" else PAGE_SIZES[job["blank_size"]]
        for _ in range(int(job["count"])):
            doc.new_page(pno=at, width=size[0], height=size[1])
            added += 1
    else:
        f = Path(job["file"] or "")
        if not f.is_file():
            raise ToolError("Eklenecek dosyayı seçin.")
        if f.suffix.lower() in PDF_EXTS:
            other = open_pdf(f)
            doc.insert_pdf(other, start_at=at)
            added = other.page_count
            other.close()
        else:
            tmp = fitz.open()
            image_page(tmp, f, (ref.width, ref.height))
            doc.insert_pdf(tmp, start_at=at)
            tmp.close()
            added = 1
    dst = job.out(src, "_duzenlenmis", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    job.log(f"   {added} sayfa eklendi.")
    return [dst]


register(Tool(
    "insert_pages", "Sayfa Ekle", "pages", "Boş sayfa, başka bir PDF ya da resim ekler; istediğiniz konuma.", "➕",
    PDF_EXTS, run_insert, [
        Option("what", "Ne eklensin", "choice", "blank",
               [("blank", "Boş sayfa"), ("file", "Başka bir PDF ya da resim")]),
        Option("file", "Eklenecek dosya", "file", "", file_filter="PDF ve resimler (*.pdf *.jpg *.jpeg *.png *.bmp *.tif *.tiff *.webp *.heic)",
               show_if={"what": "file"}),
        Option("count", "Kaç boş sayfa", "int", 1, minimum=1, maximum=500, show_if={"what": "blank"}),
        Option("blank_size", "Boş sayfa boyutu", "choice", "same", [("same", "Komşu sayfa ile aynı")] + PAGE_SIZE_CHOICES,
               show_if={"what": "blank"}),
        Option("position", "Nereye", "choice", "end",
               [("start", "En başa"), ("end", "En sona"), ("after", "Şu sayfadan sonra:")]),
        Option("after", "Sayfa no", "int", 1, minimum=1, maximum=100000, show_if={"position": "after"}),
    ], keywords="ekle boş sayfa araya", number=23))


# ------------------------------------------------------------------ 24 Kırp
def content_bbox(page: fitz.Page) -> fitz.Rect | None:
    img = render_page(page, dpi=60, gray=True)
    mask = ImageOps.invert(img).point(lambda v: 255 if v > 18 else 0)
    bb = mask.getbbox()
    if not bb:
        return None
    sx, sy = page.rect.width / img.width, page.rect.height / img.height
    return fitz.Rect(bb[0] * sx, bb[1] * sy, bb[2] * sx, bb[3] * sy)


def set_visual_crop(page: fitz.Page, r_vis: fitz.Rect):
    r_vis = r_vis & page.rect
    if r_vis.is_empty or r_vis.width < 10 or r_vis.height < 10:
        return False
    r = vis_rect(page, r_vis)
    cb = page.cropbox
    page.set_cropbox(fitz.Rect(r.x0 + cb.x0, r.y0 + cb.y0, r.x1 + cb.x0, r.y1 + cb.y0))
    return True


def run_crop(job, src: Path):
    doc = open_pdf(src)
    pages = parse_pages(job["pages"], doc.page_count)
    mode = job["mode"]
    changed = 0
    for i, p in enumerate(pages):
        job.progress(i / len(pages), f"Sayfa {p + 1}")
        page = doc[p]
        pr = page.rect
        if mode == "auto":
            bb = content_bbox(page)
            if not bb:
                continue
            pad = float(job["padding"]) * MM
            r = fitz.Rect(bb.x0 - pad, bb.y0 - pad, bb.x1 + pad, bb.y1 + pad)
        elif mode == "margins":
            r = fitz.Rect(pr.x0 + job["left"] * MM, pr.y0 + job["top"] * MM,
                          pr.x1 - job["right"] * MM, pr.y1 - job["bottom"] * MM)
        else:
            reg = job["region"]
            if not reg:
                raise ToolError("Önizlemede kırpılacak alanı seçin.")
            x0, y0, x1, y1 = reg
            r = fitz.Rect(pr.x0 + x0 * pr.width, pr.y0 + y0 * pr.height, pr.x0 + x1 * pr.width, pr.y0 + y1 * pr.height)
        if set_visual_crop(page, r):
            changed += 1
    if not changed:
        raise ToolError("Kırpılacak bir alan bulunamadı.")
    dst = job.out(src, "_kirpilmis", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    job.log(f"   {changed} sayfa kırpıldı.")
    return [dst]


register(Tool(
    "crop_pdf", "PDF Kırp", "pages", "Sayfa kenarlarını otomatik, ölçüyle ya da önizlemede seçerek kırpar.", "🔲",
    PDF_EXTS, run_crop, [
        Option("mode", "Kırpma şekli", "choice", "auto", [
            ("auto", "Beyaz kenarları otomatik kırp"), ("margins", "Kenarlardan ölçüyle kırp"),
            ("region", "Önizlemede alan seçerek")]),
        Option("padding", "Bırakılacak boşluk", "float", 3, minimum=0, maximum=50, suffix=" mm", show_if={"mode": "auto"}),
        Option("top", "Üstten", "float", 10, minimum=0, maximum=500, suffix=" mm", show_if={"mode": "margins"}),
        Option("bottom", "Alttan", "float", 10, minimum=0, maximum=500, suffix=" mm", show_if={"mode": "margins"}),
        Option("left", "Soldan", "float", 10, minimum=0, maximum=500, suffix=" mm", show_if={"mode": "margins"}),
        Option("right", "Sağdan", "float", 10, minimum=0, maximum=500, suffix=" mm", show_if={"mode": "margins"}),
        Option("region", "Kırpılacak alan", "region", None, show_if={"mode": "region"}),
        PAGES_ALL,
    ], keywords="kırp kenar boşluk crop", number=24))


# ------------------------------------------------------------------ 25 Çoklu sayfa tek kâğıda
NUP_CHOICES = [(2, "2 sayfa"), (4, "4 sayfa"), (6, "6 sayfa"), (8, "8 sayfa"), (9, "9 sayfa"), (16, "16 sayfa")]


def nup_doc(doc: fitz.Document, k: int, paper: str = "A4", order: str = "rows", border: bool = True,
            margin_mm: float = 8, gap_mm: float = 4, pages: list[int] | None = None, progress=None) -> fitz.Document:
    """k sayfayı tek kâğıda yerleştirilmiş yeni bir belge döndürür."""
    grid = {2: (2, 1), 4: (2, 2), 6: (3, 2), 8: (4, 2), 9: (3, 3), 16: (4, 4)}[k]
    doc = upright_copy(doc, pages)  # döndürülmüş sayfalar göründüğü gibi yerleşsin
    pages = list(range(doc.page_count))
    first = doc[pages[0]].rect
    src_landscape = first.width > first.height
    if paper == "source":
        W, H = min(first.width, first.height), max(first.width, first.height)
    else:
        W, H = PAGE_SIZES[paper]
    # Kaynak dikey ise 2,6,8 için kâğıt yatay; 4,9,16 için dikey
    sheet_landscape = (k in (2, 6, 8)) != src_landscape
    if sheet_landscape:
        W, H = H, W
        cols, rows = grid
    else:
        cols, rows = (grid[1], grid[0]) if k in (2, 6, 8) else grid
    margin, gap = margin_mm * MM, gap_mm * MM
    cell_w = (W - 2 * margin - (cols - 1) * gap) / cols
    cell_h = (H - 2 * margin - (rows - 1) * gap) / rows
    out = fitz.open()
    for i in range(0, len(pages), k):
        if progress:
            progress(i / len(pages))
        sheet = out.new_page(width=W, height=H)
        for j, p in enumerate(pages[i:i + k]):
            if order == "rows":
                c, r = j % cols, j // cols
            else:
                r, c = j % rows, j // rows
            cell = fitz.Rect(margin + c * (cell_w + gap), margin + r * (cell_h + gap),
                             margin + c * (cell_w + gap) + cell_w, margin + r * (cell_h + gap) + cell_h)
            sheet.show_pdf_page(cell, doc, p, keep_proportion=True)
            if border:
                sp = doc[p].rect
                scale = min(cell.width / sp.width, cell.height / sp.height)
                w, h = sp.width * scale, sp.height * scale
                inner = fitz.Rect(cell.x0 + (cell.width - w) / 2, cell.y0 + (cell.height - h) / 2,
                                  cell.x0 + (cell.width + w) / 2, cell.y0 + (cell.height + h) / 2)
                sheet.draw_rect(inner, color=(0.6, 0.6, 0.6), width=0.5)
    return out


def run_nup(job, src: Path):
    doc = open_pdf(src)
    k = int(job["per_sheet"])
    pages = parse_pages(job["pages"], doc.page_count)
    out = nup_doc(doc, k, job["paper"], job["order"], job["border"], float(job["margin"]), float(job["gap"]),
                  pages, job.progress)
    dst = job.out(src, f"_{k}li", ".pdf")
    save_pdf(out, dst)
    job.log(f"   {len(pages)} sayfa → {out.page_count} kâğıt.")
    out.close()
    doc.close()
    return [dst]


register(Tool(
    "nup", "Çoklu Sayfa Tek Kâğıda", "pages", "2, 4, 6, 8, 9 ya da 16 sayfayı tek kâğıda yerleştirir (kâğıt tasarrufu).",
    "🔳", PDF_EXTS, run_nup, [
        Option("per_sheet", "Kâğıt başına sayfa", "choice", 2, NUP_CHOICES),
        Option("paper", "Kâğıt", "choice", "A4", [("source", "Kaynak sayfa boyutu")] + PAGE_SIZE_CHOICES),
        Option("order", "Sıralama", "choice", "rows", [("rows", "Soldan sağa, sonra aşağı"), ("cols", "Yukarıdan aşağı, sonra sağa")]),
        Option("border", "Sayfaların etrafına ince çerçeve çiz", "bool", True),
        Option("margin", "Kâğıt kenar boşluğu", "float", 8, minimum=0, maximum=40, suffix=" mm"),
        Option("gap", "Sayfalar arası boşluk", "float", 4, minimum=0, maximum=40, suffix=" mm"),
        PAGES_ALL,
    ], keywords="nup 2li 4lü baskı tasarruf kitapçık", number=25))


# ------------------------------------------------------------------ 26 Boş sayfaları sil
def is_blank(page: fitz.Page, threshold: float) -> bool:
    if page.get_text("text").strip():
        return False
    img = render_page(page, dpi=40, gray=True)
    hist = img.histogram()
    dark = sum(hist[:230])
    return dark / (img.width * img.height) * 100 <= threshold


def run_remove_blank(job, src: Path):
    doc = open_pdf(src)
    thr = float(job["sensitivity"])
    blanks = []
    for p in range(doc.page_count):
        job.progress(p / doc.page_count, f"Sayfa {p + 1}")
        if is_blank(doc[p], thr):
            blanks.append(p)
    if not blanks:
        doc.close()
        job.log("   Boş sayfa bulunamadı.")
        return []
    if len(blanks) == doc.page_count:
        doc.close()
        raise ToolError("Tüm sayfalar boş görünüyor; dosya değiştirilmedi.")
    doc.delete_pages(blanks)
    dst = job.out(src, "_bos-sayfasiz", ".pdf")
    save_pdf(doc, dst)
    doc.close()
    job.log(f"   Silinen boş sayfalar: {', '.join(str(b + 1) for b in blanks)}")
    return [dst]


register(Tool(
    "remove_blank", "Boş Sayfaları Sil", "pages", "Taramalardaki boş ya da neredeyse boş sayfaları bulup kaldırır.", "🧹",
    PDF_EXTS, run_remove_blank, [
        Option("sensitivity", "Boş sayılma ölçütü", "choice", 0.5, [
            (0.1, "Tamamen boş"), (0.5, "Neredeyse boş (önerilen)"), (2.0, "Biraz leke/gölge olabilir")]),
    ], keywords="boş sayfa temizle tarama", number=26))
