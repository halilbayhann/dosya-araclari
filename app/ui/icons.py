"""Tek tip çizgi ikon seti (24×24 ızgara, yuvarlak uçlu çizgi).

Emoji yerine kullanılır: her bilgisayarda aynı görünür, tema rengine göre boyanır, her boyutta nettir.
Yeni ikon eklemek için ICONS sözlüğüne SVG iç gövdesini yazmak yeterlidir ({c} = ikon rengiyle dolgu).
"""
from __future__ import annotations

import weakref
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_FILE = '<path d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M14 3v5h5"/>'
_SEARCH = '<circle cx="11" cy="11" r="6.5"/><path d="m20.5 20.5-4.7-4.7"/>'
_SCAN = ('<path d="M3.5 8V5.5a2 2 0 0 1 2-2H8M16 3.5h2.5a2 2 0 0 1 2 2V8M20.5 16v2.5a2 2 0 0 1-2 2H16'
         'M8 20.5H5.5a2 2 0 0 1-2-2V16"/>')
_CLIP = ('<path d="M9 3.5h6v3.5H9z"/><path d="M9 5.2H7a2 2 0 0 0-2 2V19a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7.2'
         'a2 2 0 0 0-2-2h-2"/>')
_PAGE = '<rect x="4.5" y="3" width="15" height="18" rx="2"/>'

ICONS: dict[str, str] = {
    # ---- genel arayüz
    "home": '<path d="M3.5 11.5 12 4l8.5 7.5"/><path d="M6 10v9.5h12V10"/><path d="M10 19.5v-5.5h4v5.5"/>',
    "settings": ('<path d="M4 7h8.5M17.5 7H20M4 12h2.5M11.5 12H20M4 17h10.5M19.5 17h.5"/><circle cx="15" cy="7" r="2.4"/>'
                 '<circle cx="9" cy="12" r="2.4"/><circle cx="17" cy="17" r="2.4"/>'),
    "search": _SEARCH,
    "back": '<path d="M19.5 12h-15M10.5 6l-6 6 6 6"/>',
    "forward": '<path d="M4.5 12h15M13.5 6l6 6-6 6"/>',
    "first": '<path d="M5 5v14"/><path d="M19.5 12h-11M13.5 6.5 8 12l5.5 5.5"/>',
    "last": '<path d="M19 5v14"/><path d="M4.5 12h11M10.5 6.5 16 12l-5.5 5.5"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2.2h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "folder_open": ('<path d="M3.5 18.5V7a2 2 0 0 1 2-2h3.7l2 2.2h6.3a2 2 0 0 1 2 2v1.3"/>'
                    '<path d="M3.5 18.5 6 11h15.5l-2.4 7.5z"/>'),
    "file": _FILE,
    "file_text": _FILE + '<path d="M9 13h6M9 16.5h6"/>',
    "file_plus": _FILE + '<path d="M12 11.5v6M9 14.5h6"/>',
    "file_minus": _FILE + '<path d="M9 14.5h6"/>',
    "file_x": _FILE + '<path d="m9.5 12 5 5m0-5-5 5"/>',
    "file_out": _FILE + '<path d="M8.5 14.5h6.5M12.5 12l2.5 2.5-2.5 2.5"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "close": '<path d="M6 6l12 12M18 6 6 18"/>',
    "check": '<path d="m4.5 12.5 5 5L19.5 7"/>',
    "trash": '<path d="M4 7h16M9.5 7V4h5v3M6 7l1 13.5h10L18 7M10 11v6M14 11v6"/>',
    "undo": '<path d="M8.5 5.5 4 10l4.5 4.5"/><path d="M4 10h10.5a5 5 0 0 1 0 10H11"/>',
    "redo": '<path d="M15.5 5.5 20 10l-4.5 4.5"/><path d="M20 10H9.5a5 5 0 0 0 0 10H13"/>',
    "zoom_in": _SEARCH + '<path d="M11 8v6M8 11h6"/>',
    "zoom_out": _SEARCH + '<path d="M8 11h6"/>',
    "fit_width": '<path d="M3.5 5v14M20.5 5v14M7.5 12h9M10.3 9 7.3 12l3 3M13.7 9l3 3-3 3"/>',
    "fit_page": _PAGE + '<path d="M12 7.5v9M9.5 10 12 7.5l2.5 2.5M9.5 14 12 16.5l2.5-2.5"/>',
    "save": ('<path d="M5 3.5h11l4.5 4.5v10.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5.5a2 2 0 0 1 2-2z"/>'
             '<path d="M7.5 3.5V9h7.5V3.5M7 20.5V14h10v6.5"/>'),
    "up": '<path d="M12 19.5v-15M6 10.5l6-6 6 6"/>',
    "down": '<path d="M12 4.5v15M6 13.5l6 6 6-6"/>',
    "star": '<path d="M12 3.5l2.6 5.5 6 .8-4.4 4.1 1.1 5.9L12 17l-5.3 2.8 1.1-5.9-4.4-4.1 6-.8z"/>',
    "star_fill": ('<path d="M12 3.5l2.6 5.5 6 .8-4.4 4.1 1.1 5.9L12 17l-5.3 2.8 1.1-5.9-4.4-4.1 6-.8z" '
                  'fill="{c}"/>'),
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.4v.3"/>',
    "warning": '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5M12 17v.3"/>',
    "open_ext": ('<path d="M14 4h6v6M20 4l-9 9"/>'
                 '<path d="M18 14v4a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4"/>'),
    "copy": ('<rect x="8.5" y="8.5" width="12" height="12" rx="2"/>'
             '<path d="M15.5 8.5v-3a2 2 0 0 0-2-2h-8a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h3"/>'),
    "paste": _CLIP,
    "more": ('<circle cx="5" cy="12" r="1.4" fill="{c}"/><circle cx="12" cy="12" r="1.4" fill="{c}"/>'
             '<circle cx="19" cy="12" r="1.4" fill="{c}"/>'),
    "chevron_down": '<path d="m6 9 6 6 6-6"/>',
    "chevron_right": '<path d="m9 6 6 6-6 6"/>',
    "chevron_up": '<path d="m6 15 6-6 6 6"/>',
    "eye": '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
    "printer": ('<path d="M7 9V3.5h10V9"/><rect x="3" y="9" width="18" height="8" rx="2"/>'
                '<path d="M7 14h10v6.5H7z"/>'),
    "refresh": ('<path d="M4 11.5A8 8 0 0 1 18 6.7l2 2.3"/><path d="M20 4.5V9h-4.5"/>'
                '<path d="M20 12.5A8 8 0 0 1 6 17.3L4 15"/><path d="M4 19.5V15h4.5"/>'),
    "swap": '<path d="M4 8h15M15 4l4 4-4 4"/><path d="M20 16H5M9 12l-4 4 4 4"/>',
    "play": '<path d="M7.5 4.5v15l12-7.5z" fill="{c}"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="{c}"/>',
    "zap": '<path d="M13 2.5 4.5 13.5H11l-1 8L19 10h-6.5z"/>',
    "download": '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.5M4.5 19.5h15"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
    "calendar": '<rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.6 2.6 0 1 1 3.9 2.2c-.9.6-1.4 1.1-1.4 2.3M12 17v.3"/>',
    "pin": '<path d="M9 3.5h6l-1 6 3.2 3.5H6.8L10 9.5zM12 13v7.5"/>',
    "list": ('<path d="M9 6.5h11M9 12h11M9 17.5h11"/><circle cx="4.7" cy="6.5" r="1.1" fill="{c}"/>'
             '<circle cx="4.7" cy="12" r="1.1" fill="{c}"/><circle cx="4.7" cy="17.5" r="1.1" fill="{c}"/>'),
    "indent": '<path d="M4 5.5h16M11 12h9M4 18.5h16M4 9.5 7 12l-3 2.5"/>',
    "outdent": '<path d="M4 5.5h16M11 12h9M4 18.5h16M7 9.5 4 12l3 2.5"/>',
    "front": ('<rect x="8.5" y="8.5" width="12" height="12" rx="1.5" fill="{c}"/>'
              '<path d="M15.5 8.5V5a1.5 1.5 0 0 0-1.5-1.5H5A1.5 1.5 0 0 0 3.5 5v9A1.5 1.5 0 0 0 5 15.5h3.5"/>'),
    "backward": ('<rect x="3.5" y="3.5" width="12" height="12" rx="1.5"/>'
                 '<path d="M15.5 8.5H19a1.5 1.5 0 0 1 1.5 1.5v9a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 8.5 19v-3.5"/>'),
    # ---- kategoriler
    "cat_to_pdf": _FILE + '<path d="M8.5 15h6.5M12.5 12.5 15 15l-2.5 2.5"/>',
    "cat_from_pdf": _FILE + '<path d="M15 15H8.5M11 12.5 8.5 15l2.5 2.5"/>',
    "pages": ('<rect x="8" y="3" width="12" height="15" rx="2"/>'
              '<path d="M16 18v1a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h2"/>'),
    "pencil": '<path d="M4 20l1-4.6L16.4 4a2.1 2.1 0 0 1 3 3L8 18.6z"/><path d="m14.3 6.1 3 3"/>',
    "lock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/>',
    "unlock": '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7.5a4 4 0 0 1 7.7-1.5"/>',
    "compress": '<path d="M12 3v6M9 6.5l3 3 3-3M12 21v-6M9 17.5l3-3 3 3M4 12h16"/>',
    "camera": ('<path d="M4 8h3.5L9 5.5h6L16.5 8H20a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/>'
               '<circle cx="12" cy="13" r="3.5"/>'),
    "landmark": '<path d="M3.5 9.5 12 4l8.5 5.5zM6 10v7M10 10v7M14 10v7M18 10v7M3.5 20.5h17M4.5 17.3h15"/>',
    "toolbox": ('<rect x="3" y="7.5" width="18" height="12.5" rx="2"/>'
                '<path d="M9 7.5V5.5A1.5 1.5 0 0 1 10.5 4h3A1.5 1.5 0 0 1 15 5.5v2M3 13h7M14 13h7M10.5 11.5h3v3h-3z"/>'),
    # ---- belge türleri
    "image": ('<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="10" r="1.6"/>'
              '<path d="m3.5 17 5-4.5 4 3.5 3-2.5 5 4"/>'),
    "images": ('<rect x="6.5" y="6.5" width="14" height="11" rx="2"/><path d="M3.5 14V5.5a2 2 0 0 1 2-2H17"/>'
               '<path d="m7 16 3.5-3.2 3 2.6 2.2-1.8 4 3"/>'),
    "table": '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="M3 9.5h18M3 14.5h18M9 4.5v15M15 4.5v15"/>',
    "presentation": '<path d="M3 4.5h18M5 4.5V14h14V4.5M12 14v3.5M8.5 20.5l3.5-3 3.5 3"/>',
    "type": '<path d="M5 6.5V4.5h14v2M12 4.5v15M9 19.5h6"/>',
    "globe": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3.2 3 3.2 15 0 18M12 3c-3.2 3-3.2 15 0 18"/>',
    "ocr": _SCAN + '<path d="M8 9.5h8M8 12.5h8M8 15.5h5"/>',
    "ocr_text": _SCAN + '<path d="M8.5 9.5V8h7v1.5M12 8v8M10.5 16h3"/>',
    "office": ('<rect x="3.5" y="4" width="10" height="13" rx="1.5"/><path d="M6.5 8h4M6.5 11h4"/>'
               '<path d="M16.5 9h2.5a1.5 1.5 0 0 1 1.5 1.5v8A1.5 1.5 0 0 1 19 20h-7a1.5 1.5 0 0 1-1.5-1.5V17"/>'),
    # ---- sayfa işlemleri
    "merge": '<path d="M6 3.5v4c0 3.5 6 3.5 6 7.5v5M18 3.5v4c0 3.5-6 3.5-6 7.5"/><path d="m9 17.5 3 3 3-3"/>',
    "scissors": ('<circle cx="6.3" cy="7" r="2.6"/><circle cx="6.3" cy="17" r="2.6"/>'
                 '<path d="M8.4 8.6 20 17.5M8.4 15.4 20 6.5"/>'),
    "grid": ('<rect x="3.5" y="3.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="7" rx="1.5"/>'
             '<rect x="3.5" y="13.5" width="7" height="7" rx="1.5"/><rect x="13.5" y="13.5" width="7" height="7" rx="1.5"/>'),
    "rotate": '<path d="M20 12a8 8 0 1 1-2.7-6"/><path d="M20 3.5V8h-4.5"/>',
    "rotate_left": '<path d="M4 12a8 8 0 1 0 2.7-6"/><path d="M4 3.5V8h4.5"/>',
    "crop": '<path d="M7 2.5V17h14.5M2.5 7H17v14.5"/>',
    "nup": _PAGE + '<path d="M12 3v18M4.5 12h15"/>',
    "broom": _PAGE + '<path d="m9.5 9.5 5 5m0-5-5 5"/>',
    # ---- pdf düzenleme
    "hash": '<path d="M9.5 4 7.5 20M16.5 4l-2 16M4.8 9h15.4M3.8 15h15.4"/>',
    "droplet": '<path d="M12 3.5c3.6 4.2 6.2 7 6.2 10.6a6.2 6.2 0 0 1-12.4 0c0-3.6 2.6-6.4 6.2-10.6z"/>',
    "header_footer": _PAGE + '<path d="M8 7h8M8 17h8"/><path d="M8 12h8" stroke-dasharray="0.2 3"/>',
    "signature": ('<path d="M3 15.5c2-6.5 4-9.5 5.6-9.5 1.9 0-.4 9 1.8 9 1.6 0 2.2-4 3.8-4 1.4 0 1 3 2.6 3 '
                  '1.3 0 1.9-1.5 4.2-1.5"/><path d="M3 20h18"/>'),
    "redact": _PAGE + '<rect x="7.5" y="7.5" width="9" height="3.6" rx=".6" fill="{c}" stroke="none"/><path d="M8 15.5h8"/>',
    "layers": '<path d="m12 3.5 9 4.7-9 4.7-9-4.7z"/><path d="m3 12.6 9 4.7 9-4.7"/><path d="m3 16.6 9 4.7 9-4.7"/>',
    "form": _CLIP + '<path d="M9 12h6M9 16h4"/>',
    "tag": ('<path d="M3.5 12.3V5a1.5 1.5 0 0 1 1.5-1.5h7.3l8.2 8.2a1.5 1.5 0 0 1 0 2.1l-6.7 6.7a1.5 1.5 0 0 1-2.1 0z"/>'
            '<circle cx="8" cy="8" r="1.4"/>'),
    "bookmark": '<path d="M6.5 3.5h11a1 1 0 0 1 1 1V21L12 16.5 5.5 21V4.5a1 1 0 0 1 1-1z"/>',
    # ---- güvenlik ve bakım
    "wrench": ('<path d="M14.8 5.2a4.6 4.6 0 0 0-5.9 5.9L3.5 16.5a2.4 2.4 0 0 0 3.4 3.4l5.4-5.4a4.6 4.6 0 0 0 5.9-5.9'
               'l-2.9 2.9-2.6-.7-.7-2.6z"/>'),
    "compare": ('<rect x="3" y="4" width="7.5" height="16" rx="1.5"/><rect x="13.5" y="4" width="7.5" height="16" rx="1.5"/>'
                '<path d="M5.5 9h2.5M16 9h2.5M16 13h2.5"/>'),
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1.5"/><path d="M5 9v9.5a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9M10 13h4"/>',
    # ---- sıkıştırma / foto
    "contrast": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="{c}" stroke="none"/>',
    "resize": '<path d="M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7"/>',
    "pin_off": ('<path d="M12 21s6.5-5.6 6.5-11a6.5 6.5 0 0 0-13 0c0 5.4 6.5 11 6.5 11z"/><circle cx="12" cy="10" r="2.3"/>'
                '<path d="M4 3.5 20 20"/>'),
    "stamp": '<path d="M9.5 3.5h5l-1 7.5h4a2 2 0 0 1 2 2V16h-15v-3a2 2 0 0 1 2-2h4z"/><path d="M4.5 20h15"/>',
    # ---- program
    "menu": _PAGE + '<path d="M8 8h8M8 12h8M8 16h4.5"/>',
    "workflow": ('<rect x="3" y="3.5" width="6.5" height="6.5" rx="1.5"/><rect x="14.5" y="14" width="6.5" height="6.5" rx="1.5"/>'
                 '<path d="M9.5 6.7h4a4.2 4.2 0 0 1 4.2 4.2V14"/><path d="m15.2 11.5 2.5 2.5 2.5-2.5"/>'),
    # ---- yeni araçlar
    "scale": ('<path d="M12 4v16M7.5 20h9M5 7h14"/><path d="M5 7 2.6 13a2.6 2.6 0 0 0 4.8 0zM19 7l-2.4 6a2.6 2.6 0 0 0 4.8 0z"/>'),
    "mail": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="m3.5 7.5 8.5 6 8.5-6"/>',
    "scanner": '<path d="M4.5 5 19 10"/><rect x="3" y="10" width="18" height="8.5" rx="2"/><path d="M7 14.3h2M12.5 14.3h4.5"/>',
    "qr": ('<rect x="3.5" y="3.5" width="6.5" height="6.5" rx="1"/><rect x="14" y="3.5" width="6.5" height="6.5" rx="1"/>'
           '<rect x="3.5" y="14" width="6.5" height="6.5" rx="1"/>'
           '<path d="M14 14h2.6v2.6H14zM18 18h2.5v2.5H18zM18.3 14h2.2M14 18.6v1.9"/>'),
    "qr_scan": _SCAN + '<path d="M8 8h3v3H8zM13 13h3v3h-3zM13.5 8H16v2.2M8 13.5V16h2.2"/>',
    "rename": '<rect x="3" y="7.5" width="18" height="9" rx="2"/><path d="M7 10.5v3M15.5 4.5v15M13.5 4.5h4M13.5 19.5h4"/>',
    "barcode": '<path d="M4 6v12M7 6v12M10.5 6v12M13 6v12M16.5 6v12M20 6v12" /><path d="M8.6 6v9M18.3 6v9" stroke-width="1"/>',
    # ---- düzenleyici araçları
    "cursor": '<path d="M6 3.5v15.5l4-3.9 2.7 5.9 2.3-1-2.7-5.8H18z"/>',
    "text_edit": '<path d="M4 6.5h8M4 11.5h5.5M4 16.5h7"/><path d="M17 5v14M15 5h4M15 19h4"/>',
    "rect": '<rect x="3.5" y="5.5" width="17" height="13" rx="1.5"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="8.7" ry="6.5"/>',
    "line": '<path d="M5 19 19 5"/>',
    "arrow": '<path d="M5 19 19 5M10 5h9v9"/>',
    "ink": '<path d="M3.5 17c2.5-7 5.2-9.2 6.6-7.6 1.6 1.8-2.6 6.6 0 7.6 2 .8 3.4-4.6 5.9-4.6 2 0 2 3.1 4.5 3.1"/>',
    "highlighter": '<path d="M15 4.5 19.5 9 10 18.5H6.5l-1-1V14z"/><path d="M3.5 21h8"/>',
    "underline": '<path d="M7 4v7a5 5 0 0 0 10 0V4M5 20h14"/>',
    "strike": ('<path d="M4 12h16M16.3 7.6C15.8 5.6 14.1 4.5 12 4.5c-2.5 0-4.2 1.3-4.2 3.3 0 1.2.6 2.1 1.8 2.8'
               'M7.6 16.2c.5 2 2.1 3.3 4.6 3.3 2.6 0 4.4-1.4 4.4-3.4 0-.6-.1-1.1-.4-1.6"/>'),
    "note": ('<path d="M4 5.5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2V14l-6.5 6.5H6a2 2 0 0 1-2-2z"/>'
             '<path d="M20 14h-4.5a2 2 0 0 0-2 2v4.5"/>'),
    "eraser": ('<path d="M9.8 19.5 4.2 14a1.6 1.6 0 0 1 0-2.2l8.2-8.2a1.6 1.6 0 0 1 2.2 0l5.3 5.3a1.6 1.6 0 0 1 0 2.2'
               'l-8.3 8.4zM8.2 8 16 15.8M9.8 19.5h10.5"/>'),
    "link": ('<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2"/>'
             '<path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2"/>'),
    "bold": '<path d="M7 4.5h6a3.5 3.5 0 0 1 0 7H7zM7 11.5h7a4 4 0 0 1 0 8H7z"/>',
    "italic": '<path d="M10 4.5h7M7 19.5h7M14 4.5l-4 15"/>',
    "align_left": '<path d="M4 5.5h16M4 10h10M4 14.5h16M4 19h10"/>',
    "align_center": '<path d="M4 5.5h16M7 10h10M4 14.5h16M7 19h10"/>',
    "align_right": '<path d="M4 5.5h16M10 10h10M4 14.5h16M10 19h10"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    "tick_box": '<rect x="4" y="4" width="16" height="16" rx="2.5"/><path d="m8 12.3 2.8 2.8L16 9.5"/>',
}

# Araç kimliği → ikon adı
TOOL_ICONS = {
    "word_to_pdf": "file_text", "excel_to_pdf": "table", "ppt_to_pdf": "presentation", "images_to_pdf": "image",
    "text_to_pdf": "type", "html_to_pdf": "globe", "scan_to_pdf": "scanner",
    "pdf_to_word": "file_text", "pdf_to_excel": "table", "pdf_to_ppt": "presentation", "pdf_to_images": "image",
    "pdf_to_text": "type", "extract_images": "images",
    "image_convert": "refresh", "office_convert": "office", "ocr_pdf": "ocr", "ocr_text": "ocr_text",
    "merge": "merge", "split": "scissors", "delete_pages": "file_x", "extract_pages": "file_out", "organize": "grid",
    "rotate": "rotate", "insert_pages": "file_plus", "crop_pdf": "crop", "nup": "nup", "remove_blank": "broom",
    "page_numbers": "hash", "watermark": "droplet", "header_footer": "header_footer", "pdf_editor": "pencil",
    "sign": "signature", "redact": "redact", "flatten": "layers", "form_fill": "form", "metadata": "tag",
    "bookmarks": "bookmark",
    "encrypt": "lock", "decrypt": "unlock", "repair": "wrench", "compare": "compare", "pdfa": "archive",
    "compress_pdf": "compress", "compress_ppt": "presentation", "compress_office": "file_text",
    "compress_image": "image", "grayscale_pdf": "contrast",
    "resize_image": "resize", "crop_image": "crop", "rotate_image": "rotate", "watermark_image": "stamp",
    "strip_metadata": "pin_off",
    "context_menu": "menu", "workflows": "workflow",
    "udf_convert": "scale", "eyp_open": "mail",
    "qr_create": "qr", "qr_read": "qr_scan", "batch_rename": "rename",
    "barcode_create": "barcode",
}

CATEGORY_ICONS = {"to_pdf": "cat_to_pdf", "from_pdf": "cat_from_pdf", "convert": "swap", "pages": "pages",
                  "edit": "pencil", "security": "lock", "compress": "compress", "photo": "camera",
                  "official": "landmark", "utility": "toolbox", "general": "zap"}


def svg(name: str, color: str, stroke: float = 1.8) -> str:
    body = ICONS.get(name) or ICONS["file"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">'
            f'{body.replace("{c}", color)}</svg>')


@lru_cache(maxsize=2048)
def pixmap(name: str, color: str, size: int = 20, dpr: float = 2.0, stroke: float = 1.8) -> QPixmap:
    px = max(1, round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    renderer = QSvgRenderer(QByteArray(svg(name, color, stroke).encode("utf-8")))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, px, px))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name: str, color: str, on_color: str | None = None, disabled: str | None = None, size: int = 20) -> QIcon:
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, on_color or color, size), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(name, on_color or color, size), QIcon.Active, QIcon.On)
    if disabled:
        ic.addPixmap(pixmap(name, disabled, size), QIcon.Disabled, QIcon.Off)
        ic.addPixmap(pixmap(name, disabled, size), QIcon.Disabled, QIcon.On)
    return ic


def themed(name: str, role: str = "text", size: int = 20) -> QIcon:
    """Tema renklerine göre ikon. role: text | muted | accent | white | ok | err"""
    from . import theme
    c = theme.C
    if role == "white":
        return icon(name, "#FFFFFF", "#FFFFFF", "#FFFFFF", size)
    if role == "accent":
        return icon(name, c["accent"], c["accent"], c["muted"], size)
    if role in ("ok", "err"):
        return icon(name, c[role], c[role], c["muted"], size)
    base = c["muted"] if role == "muted" else c["text"]
    return icon(name, base, c["accent"], c["border_strong"] if "border_strong" in c else c["muted"], size)


_bound: list[tuple] = []


def bind(widget, name: str, role: str = "text", size: int = 18):
    """Düğmeye tema değişince kendiliğinden yenilenen ikon bağlar."""
    widget.setIcon(themed(name, role, size))
    widget.setIconSize(QSize(size, size))
    _bound.append((weakref.ref(widget), name, role, size))
    return widget


def refresh():
    """Tema değişti: bağlı tüm ikonları yeni renklerle yeniden çiz."""
    alive = []
    for ref, name, role, size in _bound:
        w = ref()
        if w is None:
            continue
        try:
            w.setIcon(themed(name, role, size))
        except RuntimeError:  # Qt nesnesi silinmiş
            continue
        alive.append((ref, name, role, size))
    _bound[:] = alive


def tile(name: str, color: str, size: int = 40, radius: float = 0.28) -> QPixmap:
    """Yumuşak renkli zemin üzerinde ikon (araç kartı ve başlıklar için)."""
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    soft = QColor(color)
    soft.setAlpha(34)
    p.setBrush(soft)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * radius, size * radius)
    inner = round(size * 0.56)
    off = (size - inner) / 2
    p.drawPixmap(QRectF(off, off, inner, inner), pixmap(name, QColor(color).name(), inner, dpr, 1.9),
                 QRectF(0, 0, inner * dpr, inner * dpr))
    p.end()
    return pm


def tool_icon_name(tool) -> str:
    return TOOL_ICONS.get(tool.id, "file")


def tool_tile(tool, size: int = 40) -> QPixmap:
    from ..core import CATEGORY_COLORS
    return tile(tool_icon_name(tool), CATEGORY_COLORS.get(tool.category, "#687187"), size)


def tool_icon(tool, size: int = 18) -> QIcon:
    from ..core import CATEGORY_COLORS
    col = CATEGORY_COLORS.get(tool.category, "#687187")
    return icon(tool_icon_name(tool), col, col, None, size)
