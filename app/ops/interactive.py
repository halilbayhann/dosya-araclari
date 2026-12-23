"""Kendi ekranı olan araçlar (21, 30, 31, 33, 49, 50). Çalışma mantıkları arayüz modüllerindedir."""
from ..core import Tool, register
from ..utils import PDF_EXTS, IMAGE_EXTS

register(Tool(
    "organize", "PDF Sayfa Düzenleyici", "pages",
    "Ayrı pencerede açılır: birleştir, böl, sayfa ekle/çıkar/sil, döndür, çok sayfa tek kâğıda — hepsi tek ekranda, "
    "sürükle-bırak ile.", "🗃️",
    PDF_EXTS + IMAGE_EXTS, custom="organize",
    keywords="sırala düzenle sürükle küçük resim organize birleştir böl sayfa", number=21))

register(Tool(
    "pdf_editor", "PDF Düzenle", "edit",
    "PDF'e yazı, resim, şekil, vurgu, not ve serbest çizim ekleyin; alanları elle karartın.", "✏️",
    PDF_EXTS, custom="editor", keywords="düzenle yazı ekle resim şekil vurgula not çizim edit", number=30))

register(Tool(
    "sign", "PDF İmzala", "edit",
    "İmzanızı fareyle çizin, yazın ya da resim olarak yükleyin; PDF'te istediğiniz yere yerleştirin.", "✍️",
    PDF_EXTS, custom="sign", keywords="imza imzala sign", number=31))

register(Tool(
    "form_fill", "Form Doldur", "edit",
    "PDF formlarındaki alanları bir listede kolayca doldurun; isterseniz düzleştirin.", "📋",
    PDF_EXTS, custom="form", keywords="form doldur alan dilekçe başvuru", number=33))

register(Tool(
    "context_menu", "Sağ Tık Menüsü", "general",
    "Dosyalara sağ tıklayınca 'Dosya Araçları' menüsü çıksın: PDF'ye çevir, birleştir, sıkıştır…", "🖱️",
    (), custom="context_menu", keywords="sağ tık menü explorer kısayol", number=49))

register(Tool(
    "workflows", "İş Akışları", "general",
    "Birkaç işlemi sıraya koyup tek tıkla çalıştırın (ör. Birleştir → Sıkıştır → Şifrele).", "⚡",
    ("*",), custom="workflows", keywords="iş akışı otomasyon zincir toplu", number=50))
