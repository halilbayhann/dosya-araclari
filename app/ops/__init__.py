"""Araç modülleri.

Dosya Araçları tüm araçları kaydetmek için load_all() çağırır. PDF Sayfa Düzenleyici yalnızca ihtiyaç
duyduğu modülleri (pages, compress) içe aktarır; böylece exe'si Office/OCR/dönüştürme kütüphanelerini taşımaz.
"""


def load_all():
    from . import (convert_to_pdf, convert_from_pdf, other_convert, pages, content,  # noqa: F401
                   security, compress, images, interactive, official, utility)
