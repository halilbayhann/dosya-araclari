"""35-38: Şifreleme, şifre kaldırma, onarma, karşılaştırma."""
from __future__ import annotations

import difflib
import secrets
from pathlib import Path

import pymupdf as fitz
from PIL import ImageChops

from ..core import Option, Tool, ToolError, register
from ..utils import PDF_EXTS, open_pdf, render_page, save_pdf, text_box, upright_copy


# ------------------------------------------------------------------ 35 Şifrele
def run_encrypt(job, src: Path):
    user_pw = job["user_pw"] or ""
    if len(user_pw) < 1:
        raise ToolError("Bir açılış şifresi yazın.")
    if job["user_pw2"] != user_pw:
        raise ToolError("Şifreler birbiriyle aynı değil.")
    doc = open_pdf(src)
    perm = 0
    if job["allow_print"]:
        perm |= fitz.PDF_PERM_PRINT | fitz.PDF_PERM_PRINT_HQ
    if job["allow_copy"]:
        perm |= fitz.PDF_PERM_COPY | fitz.PDF_PERM_ACCESSIBILITY
    else:
        perm |= fitz.PDF_PERM_ACCESSIBILITY
    if job["allow_edit"]:
        perm |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ASSEMBLE
    if job["allow_annot"]:
        perm |= fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_FORM
    owner_pw = job["owner_pw"] or ""
    restricted = not (job["allow_print"] and job["allow_copy"] and job["allow_edit"] and job["allow_annot"])
    if not owner_pw:
        owner_pw = secrets.token_urlsafe(24) if restricted else user_pw
    dst = job.out(src, "_sifreli", ".pdf")
    doc.save(str(dst), garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_AES_256,
             owner_pw=owner_pw, user_pw=user_pw, permissions=perm)
    doc.close()
    return [dst]


register(Tool(
    "encrypt", "PDF Şifrele", "security",
    "PDF'e açılış şifresi koyar (AES-256); yazdırma, kopyalama ve düzenlemeyi kısıtlayabilir.", "🔒",
    PDF_EXTS, run_encrypt, [
        Option("user_pw", "Açılış şifresi", "password", ""),
        Option("user_pw2", "Şifre (tekrar)", "password", ""),
        Option("allow_print", "Yazdırmaya izin ver", "bool", True),
        Option("allow_copy", "Metin kopyalamaya izin ver", "bool", True),
        Option("allow_edit", "Düzenlemeye izin ver", "bool", False),
        Option("allow_annot", "Not eklemeye ve form doldurmaya izin ver", "bool", True),
        Option("owner_pw", "Yetkili şifresi (isteğe bağlı)", "password", "",
               help="Kısıtlamaları kaldırabilmek için gereken ayrı şifre. Boşsa rastgele oluşturulur."),
    ], keywords="şifre parola koru kilitle güvenlik", number=35))


# ------------------------------------------------------------------ 36 Şifre kaldır
def run_decrypt(job, src: Path):
    doc = fitz.open(str(src))
    if not doc.is_encrypted and not doc.needs_pass:
        doc.close()
        raise ToolError("Bu PDF zaten şifresiz.")
    if doc.needs_pass:
        if not doc.authenticate(job["password"] or ""):
            doc.close()
            raise ToolError("Şifre yanlış.")
    dst = job.out(src, "_sifresiz", ".pdf")
    doc.save(str(dst), garbage=3, deflate=True, encryption=fitz.PDF_ENCRYPT_NONE)
    doc.close()
    return [dst]


register(Tool(
    "decrypt", "Şifre Kaldır", "security",
    "Şifresini bildiğiniz PDF'ten şifreyi ve yazdırma/kopyalama kısıtlamalarını kaldırır.", "🔓",
    PDF_EXTS, run_decrypt, [
        Option("password", "PDF şifresi", "password", "",
               help="Yalnızca kısıtlama (yazdırma/kopyalama yasağı) varsa boş bırakabilirsiniz."),
    ], keywords="şifre kaldır kilit aç parola", number=36))


# ------------------------------------------------------------------ 37 Onar
def run_repair(job, src: Path):
    import pikepdf
    tmp = job.tmp() / "onarilan.pdf"
    method = None
    try:
        with pikepdf.open(str(src), attempt_recovery=True) as pdf:
            pdf.save(str(tmp), fix_metadata_version=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        method = "qpdf"
    except pikepdf.PasswordError as e:
        raise ToolError("PDF şifreli; önce şifresini kaldırın.") from e
    except Exception:
        tmp = src
    try:
        doc = fitz.open(str(tmp))
    except Exception as e:
        raise ToolError("Dosya onarılamayacak kadar bozuk.") from e
    if doc.needs_pass:
        doc.close()
        raise ToolError("PDF şifreli; önce şifresini kaldırın.")
    if doc.page_count == 0:
        doc.close()
        raise ToolError("Dosyada kurtarılabilir sayfa bulunamadı.")
    bad = 0
    for p in doc:
        try:
            p.get_pixmap(dpi=10)
        except Exception:
            bad += 1
    dst = job.out(src, "_onarilmis", ".pdf")
    doc.save(str(dst), garbage=4, deflate=True, clean=True)
    job.log(f"   {doc.page_count} sayfa kurtarıldı" + (f", {bad} sayfa hâlâ sorunlu" if bad else "") +
            (" (yapı yeniden kuruldu)" if method or doc.is_repaired else "") + ".")
    doc.close()
    return [dst]


register(Tool(
    "repair", "Bozuk PDF Onar", "security", "Açılmayan ya da hatalı PDF dosyalarını onarmaya çalışır.", "🛠️",
    PDF_EXTS, run_repair, [], keywords="onar bozuk hatalı açılmıyor kurtar", number=37))


# ------------------------------------------------------------------ 38 Karşılaştır
HL_DEL = (0.95, 0.25, 0.25)
HL_INS = (0.15, 0.75, 0.3)
HL_CHG = (0.98, 0.7, 0.1)


def _words(doc):
    out = []
    for pno, page in enumerate(doc):
        rot = page.rotation_matrix
        for w in page.get_text("words", sort=True):
            out.append((w[4], pno, fitz.Rect(w[:4]) * rot))
    return out


def _side_by_side(a, b, gap=24):
    out = fitz.open()
    n = max(a.page_count, b.page_count)
    offsets = []
    for i in range(n):
        ra = a[i].rect if i < a.page_count else fitz.Rect(0, 0, 0, 0)
        rb = b[i].rect if i < b.page_count else fitz.Rect(0, 0, 0, 0)
        w = ra.width + gap + rb.width
        h = max(ra.height, rb.height) + 30
        page = out.new_page(width=max(w, 200), height=h)
        if i < a.page_count:
            page.show_pdf_page(fitz.Rect(0, 30, ra.width, 30 + ra.height), a, i)
        if i < b.page_count:
            page.show_pdf_page(fitz.Rect(ra.width + gap, 30, ra.width + gap + rb.width, 30 + rb.height), b, i)
        page.draw_line((ra.width + gap / 2, 0), (ra.width + gap / 2, h), color=(0.7, 0.7, 0.7), width=1)
        offsets.append((fitz.Point(0, 30), fitz.Point(ra.width + gap, 30)))
    return out, offsets


def run_compare(job):
    fa, fb = job.files[0], job.files[1]
    # döndürülmüş sayfalar yan yana görünümde de göründüğü gibi olsun (show_pdf_page /Rotate'i yok sayar)
    a, b = upright_copy(open_pdf(fa)), upright_copy(open_pdf(fb))
    out, offsets = _side_by_side(a, b)
    changes = []
    if job["mode"] == "text":
        job.progress(0.1, "Metinler okunuyor")
        wa, wb = _words(a), _words(b)
        if not wa and not wb:
            raise ToolError("Belgelerde yazı yok (taranmış olabilir). 'Görsel karşılaştırma' seçeneğini kullanın.")
        norm = (lambda s: s.casefold()) if job["ignore_case"] else (lambda s: s)
        job.progress(0.3, "Farklar hesaplanıyor")
        sm = difflib.SequenceMatcher(None, [norm(w[0]) for w in wa], [norm(w[0]) for w in wb], autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            color = {"delete": HL_DEL, "insert": HL_INS, "replace": HL_CHG}[tag]
            for t, pno, r in wa[i1:i2]:
                out[pno].draw_rect(r + (offsets[pno][0].x, offsets[pno][0].y) * 2, fill=HL_DEL if tag == "delete" else color,
                                   width=0, fill_opacity=0.35)
            for t, pno, r in wb[j1:j2]:
                out[pno].draw_rect(r + (offsets[pno][1].x, offsets[pno][1].y) * 2, fill=HL_INS if tag == "insert" else color,
                                   width=0, fill_opacity=0.35)
            old = " ".join(w[0] for w in wa[i1:i2])
            new = " ".join(w[0] for w in wb[j1:j2])
            pg = (wb[j1][1] if j2 > j1 else wa[i1][1]) + 1
            label = {"delete": "Silindi", "insert": "Eklendi", "replace": "Değişti"}[tag]
            changes.append(f"Sayfa {pg} · {label}: " + (f"“{old[:80]}” → “{new[:80]}”" if tag == "replace"
                                                         else f"“{(old or new)[:120]}”"))
    else:
        for i in range(min(a.page_count, b.page_count)):
            job.progress(0.1 + 0.8 * i / max(1, a.page_count), f"Sayfa {i + 1}")
            ia, ib = render_page(a[i], 72, gray=True), render_page(b[i], 72, gray=True)
            if ia.size != ib.size:
                ia = ia.resize(ib.size)
            diff = ImageChops.difference(ia, ib).point(lambda v: 255 if v > 40 else 0)
            cell = 6
            sx, sy = b[i].rect.width / ib.width * cell, b[i].rect.height / ib.height * cell
            cells = diff.reduce(cell)  # her hücre, içindeki farkların ortalaması
            found = 0
            px = cells.load()
            for y in range(cells.height):
                x = 0
                while x < cells.width:
                    if px[x, y]:
                        x0 = x
                        while x < cells.width and px[x, y]:
                            x += 1
                        r = fitz.Rect(x0 * sx, y * sy, x * sx, (y + 1) * sy)
                        out[i].draw_rect(r + (offsets[i][1].x, offsets[i][1].y) * 2, fill=HL_DEL, width=0,
                                         fill_opacity=0.4)
                        found += 1
                    x += 1
            if found:
                changes.append(f"Sayfa {i + 1}: görsel farklılık var")
        if a.page_count != b.page_count:
            changes.append(f"Sayfa sayıları farklı: {a.page_count} ve {b.page_count}")
    for i, page in enumerate(out):
        from ..utils import draw_text
        draw_text(page, 8, 20, f"ESKİ: {fa.name}", 10, "arial_bold", "#B03030")
        draw_text(page, offsets[i][1].x + 8, 20, f"YENİ: {fb.name}", 10, "arial_bold", "#1E7B34")
    # özet sayfası
    summary = out.new_page(pno=0, width=595, height=842)
    head = (f"KARŞILAŞTIRMA RAPORU\n\nEski: {fa.name}\nYeni: {fb.name}\n\n"
            f"Toplam {len(changes)} fark bulundu.\n"
            "Renkler: kırmızı = silinen, yeşil = eklenen, turuncu = değişen.\n\n")
    body = "\n".join(changes[:45]) if changes else "Belgeler arasında fark bulunamadı."
    if len(changes) > 45:
        body += f"\n… ve {len(changes) - 45} fark daha (sonraki sayfalarda işaretli)."
    text_box(summary, fitz.Rect(40, 40, 555, 820), head + body, 10, "arial")
    dst = job.out(fb, "_karsilastirma", ".pdf")
    save_pdf(out, dst)
    out.close()
    a.close()
    b.close()
    job.log(f"   {len(changes)} fark bulundu.")
    return [dst]


register(Tool(
    "compare", "İki PDF'i Karşılaştır", "security",
    "İki PDF arasındaki farkları bulur ve yan yana, renkli işaretlenmiş bir rapor oluşturur.", "⚖️",
    PDF_EXTS, run_compare, [
        Option("mode", "Karşılaştırma türü", "choice", "text",
               [("text", "Yazı karşılaştırma (kelime kelime)"), ("visual", "Görsel karşılaştırma (taranmış belgeler)")]),
        Option("ignore_case", "Büyük/küçük harf farkını yok say", "bool", True, show_if={"mode": "text"}),
    ], batch=False, min_files=2, max_files=2, keywords="karşılaştır fark diff eski yeni sürüm", number=38,
    note="Listeye önce ESKİ, sonra YENİ dosyayı ekleyin."))
