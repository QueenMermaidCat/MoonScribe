"""
MoonScribe — a calm rich text editor for notes, with session-only tabs.

Build progress (see MOONSCRIBE_SPEC.md):
  [x] Step 1: Main window + editor
  [x] Step 2: File system
  [x] Step 3: Toolbar
  [x] Step 4: Emoji bar
  [x] Step 5: Status bar
  [x] Step 6: Glyph panel
  [x] Step 7: Themes
  [x] Step 8: Autosave/recovery + spellchecker
"""

import base64
import json
import math
import os
import random
import re
import shutil
import sys
import tempfile


def resource_path(*parts):
    """Absolute path to a bundled asset, working both as a script and a frozen EXE.

    PyInstaller unpacks bundled data into a temp dir it exposes as sys._MEIPASS;
    running from source, assets sit next to this file.
    """
    if getattr(sys, "frozen", False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, *parts)

from PyQt6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QMarginsF,
    QMimeData,
    QModelIndex,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSettings,
    QSortFilterProxyModel,
    QSize,
    QSizeF,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QConicalGradient,
    QDesktopServices,
    QDrag,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QIcon,
    QImage,
    QKeySequence,
    QLinearGradient,
    QPageLayout,
    QPageSize,
    QPainter,
    QPainterPath,
    QPalette,
    QPdfWriter,
    QPen,
    QPixmap,
    QRadialGradient,
    QStandardItem,
    QStandardItemModel,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextFrameFormat,
    QTextLength,
    QTextListFormat,
    QTextTable,
    QTextTableFormat,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListView,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyledItemDelegate,
    QTabWidget,
    QTextEdit,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)
from PyQt6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkReply,
    QNetworkRequest,
)

try:
    from spellchecker import SpellChecker
except Exception:  # pyspellchecker not installed — spellcheck disables gracefully.
    SpellChecker = None

# .mnote is MoonScribe's own fully-editable format (rich-text HTML on disk).
# Save/Save As always write it; HTML/PDF/TXT are one-way exports.
NATIVE_EXT = ".mnote"
SAVE_FILTER = "MoonScribe Note (*.mnote)"
# A Notebook bundles every open tab into one portable file (JSON of names +
# rich-text HTML), so a whole set of notes can be reopened together on request.
NOTEBOOK_EXT = ".mnotebook"
NOTEBOOK_FILTER = "MoonScribe Notebook (*.mnotebook)"
OPEN_FILTER = (
    "MoonScribe & readable files (*.mnote *.html *.htm *.txt);;"
    "MoonScribe Note (*.mnote);;"
    "Web Page (*.html *.htm);;"
    "Text File (*.txt);;"
    "All Files (*)"
)

# Background artwork for the Cosmic theme, shipped alongside the script.
COSMIC_ART = resource_path("MoonscribeTextbox.png")

# App / taskbar icon (the crescent-moon artwork), shipped alongside the script.
ICON_PNG = resource_path("Icon-MoonScribe.png")

# This build's version, and where to look for newer ones.  On launch the app
# quietly asks GitHub's public API for the latest release and, if it's newer,
# shows a gentle in-app notice pointing at the releases page.  Bump APP_VERSION
# on every release so older copies out in the wild know they're behind.
APP_VERSION = "1.5.0"
GITHUB_REPO = "QueenMermaidCat/MoonScribe"
LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"


def parse_version(text):
    """Turn a tag like 'v1.2.3' into a comparable tuple (1, 2, 3).

    Returns None when there's nothing numeric to compare, and stops at the first
    non-numeric piece (so '1.2.0-beta' reads as (1, 2, 0)).  Kept deliberately
    forgiving: a weird tag simply means "don't claim there's an update".
    """
    if not text:
        return None
    cleaned = str(text).strip().lstrip("vV").strip()
    numbers = []
    for piece in cleaned.split("."):
        digits = ""
        for ch in piece:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        numbers.append(int(digits))
    return tuple(numbers) if numbers else None

# Markers wrapping the theme CSS baked into saved .html, so a note opens outside
# MoonScribe looking like its theme.  file_open() strips this block so re-opening
# in the app follows the live theme instead of the baked-in one.
THEME_MARK_START = "/* MOONSCRIBE-THEME-START */"
THEME_MARK_END = "/* MOONSCRIBE-THEME-END */"
_THEME_BLOCK_RE = re.compile(
    r"\n*" + re.escape(THEME_MARK_START) + r".*?" + re.escape(THEME_MARK_END) + r"\n*",
    re.DOTALL,
)

# Bundled Allura font for the "MoonScribe" logo, so it renders identically even
# when the font isn't installed on the user's machine.  register_logo_font()
# fills this in once a QApplication exists; until then it holds the fallback.
ALLURA_FONT = resource_path("assets", "fonts", "Allura-Regular.ttf")
LOGO_FONT_FAMILY = "Allura"


def register_logo_font():
    """Load the bundled Allura font and remember its real family name.

    Must be called after the QApplication is created.  Falls back gracefully to
    a script-like family if the file is missing or fails to load.
    """
    global LOGO_FONT_FAMILY
    font_id = QFontDatabase.addApplicationFont(ALLURA_FONT)
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id != -1 else []
    if families:
        LOGO_FONT_FAMILY = families[0]
    return LOGO_FONT_FAMILY


# Generated caret PNGs go in a writable temp dir (the bundle dir is read-only).
_CARET_DIR = os.path.join(tempfile.gettempdir(), "moonscribe_cache")
_caret_cache = {}


def caret_icon(color):
    """Return a QSS-friendly path to a downward chevron tinted `color`.

    Qt hides a QComboBox's native arrow once ::drop-down is styled, so we supply
    our own.  Rendered at 2x and cached per colour so it stays crisp.
    """
    if color in _caret_cache:
        return _caret_cache[color]
    scale = 2
    w, h = 14 * scale, 8 * scale
    pix = QPixmap(w, h)
    pix.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color))
    pen.setWidthF(1.6 * scale)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    inset = 3 * scale
    path = QPainterPath()
    path.moveTo(inset, inset)
    path.lineTo(w / 2, h - inset)
    path.lineTo(w - inset, inset)
    painter.drawPath(path)
    painter.end()

    os.makedirs(_CARET_DIR, exist_ok=True)
    out = os.path.join(_CARET_DIR, "caret_" + color.lstrip("#") + ".png")
    pix.save(out)
    qss_path = out.replace("\\", "/")
    _caret_cache[color] = qss_path
    return qss_path

# Emoji ordered by theme (see MOONSCRIBE_SPEC.md):
# magical/mystical, gems, moons, battle, mythical creatures, weather, animals,
# nature, holiday/seasonal.
EMOJIS = [
    # Magical / mystical (incl. cosmic)
    "🔮", "🧿", "🕯️", "⚗️",
    "✨", "🌟", "⭐", "💫", "🌠", "☄️", "🪐", "🌌",
    # Gems / treasure
    "💎", "💍", "💠", "👑",
    # Moons (all phases, incl. every crescent)
    "🌑", "🌒", "🌓", "🌔", "🌕", "🌖", "🌗", "🌘", "🌙", "🌚", "🌛", "🌜", "🌝",
    # Hearts (every heart)
    "❤️", "🧡", "💛", "💚", "💙", "💜", "🤎", "🖤", "🤍", "♥️",
    "💗", "💓", "💞", "💕", "💖", "💘", "💝", "💟", "❣️", "💔",
    "💌", "💋",
    # Girly / cute
    "🌷", "🌺", "🌻", "🌼", "💐", "🎀", "💄", "💅", "👛", "👜",
    "🧁", "🍰", "🍓", "🍒", "🍭", "🩰",
    # Battle / weapons
    "⚔️", "🗡️", "🛡️", "🏹", "🪓", "🔱", "🗿", "💥", "🎯", "🏰",
    # Nature / plants
    "🌸", "🌹", "🍃", "🍁", "🌿",
    # Mythical creatures
    "🧙", "🧚", "🧛", "🧜", "🧝", "🧞", "🦄", "🐉", "🐲",
    # Weather / elemental (moons excluded)
    "☀️", "🌤️", "⛅", "🌥️", "☁️", "🌦️", "🌧️", "⛈️", "🌩️", "🌨️",
    "❄️", "☃️", "🌬️", "🌪️", "🌫️", "🌈", "⚡", "🔥", "💧", "🌊",
    # Cats (every cat face + cat animals)
    "🐱", "🐈", "😺", "😸", "😹", "😻", "😼", "😽", "🙀", "😿", "😾",
    "🦁", "🐯", "🐅", "🐆",
    # Animals — mammals
    "🐶", "🐕", "🦮", "🐕‍🦺", "🐩", "🐺", "🦊", "🦝",
    "🐴", "🐎", "🦓", "🦌", "🐮", "🐂", "🐃", "🐄",
    "🐷", "🐖", "🐗", "🐽", "🐏", "🐑", "🐐", "🐪", "🐫", "🦙", "🦒",
    "🐘", "🦏", "🦛", "🐭", "🐁", "🐀", "🐹", "🐰", "🐇",
    "🐿️", "🦔", "🦇", "🐻", "🐨", "🐼", "🦥", "🦦", "🦨",
    "🦘", "🦡", "🦧", "🦍",
    # Animals — birds
    "🐔", "🐓", "🐣", "🐤", "🐥", "🐦", "🐧", "🕊️", "🦅", "🦆",
    "🦢", "🦉", "🦩", "🦚", "🦜", "🦃",
    # Animals — reptiles & amphibians
    "🐸", "🐊", "🐢", "🦎", "🐍",
    # Animals — sea life
    "🐳", "🐋", "🐬", "🐟", "🐠", "🐡", "🦈", "🐙", "🐚",
    "🦀", "🦞", "🦐", "🦑",
    # Animals — bugs & minibeasts
    "🐌", "🦋", "🐛", "🐜", "🐝", "🐞", "🦗",
    "🕷️", "🕸️", "🦂", "🦟", "🦠", "🐾",
    # Holiday / seasonal — winter & Christmas
    "🎄", "🎅", "🤶", "🎁", "🔔", "⛄", "🛷", "🧦", "🧣", "🧤", "⛸️",
    # Holiday / seasonal — Hanukkah, Diwali & lanterns
    "🕎", "🪔", "🏮", "🧧",
    # Holiday / seasonal — celebration & New Year
    "🎆", "🎇", "🧨", "🎉", "🎊", "🥂", "🍾", "🥳",
    # Holiday / seasonal — Halloween & spooky
    "🎃", "👻", "💀", "☠️", "⚰️", "🧟", "🍬",
    # Holiday / seasonal — autumn, Thanksgiving & spring
    "🍂", "🌽", "🥧", "🥚",
    # Objects (at the very end)
    "📜", "📖", "🗝️",
]

# Glyphs for the dockable left panel (see MOONSCRIBE_SPEC.md).
GLYPHS = [
    # Crescent moons stay at the top.
    "☽", "☾",
    # Line-art glyphs (calm, monochrome aesthetic).
    # Stars / sparkles
    "★", "☆", "✦", "✧", "✩", "✪", "✫", "✬", "✭", "✮", "✯", "✰",
    "✱", "✲", "✵", "✶", "✷", "✸", "✹", "✺", "✻", "✼", "✽",
    "⋆", "⁂", "❂", "❈", "❉", "❊", "❋", "⚝",
    # Flowers / ornaments
    "✾", "✿", "❀", "❁", "❃", "⚘", "☥", "❦", "❧",
    # Sky / weather
    "☀", "☼", "☁", "☂", "☃", "❄", "☄",
    # Planets / astro (rendered with an underline mark by the system font)
    "☉", "☿", "♀", "♁", "♂", "♃", "♄", "♅", "♆", "♇",
    "⚷", "⚸", "⚹", "⚚",
    # --- Colored emoji-style tiles pushed to the end for aesthetics ---
    # Symbols group; ⚜ yellow tile, ✡ / ⚛ purple tiles (⚛ last, next to zodiac)
    "☯", "☮", "✝", "⚜", "✡", "⚛",
    # Zodiac (render as purple tiles) — last
    "♈", "♉", "♊", "♋", "♌", "♍", "♎", "♏", "♐", "♑", "♒", "♓",
]

# Color palettes for the three themes (see MOONSCRIBE_SPEC.md).
# The chrome (menus/toolbars/panels/status bar) uses a subtle vertical gradient
# from chrome_top to chrome_bottom.  "cosmic" flags the theme whose editor shows
# a painted nebula scene instead of a flat background.
DEFAULT_THEME = "MoonScribe Dark"
THEMES = {
    "MoonScribe Dark": {
        "chrome_top": "#242430",
        "chrome_bottom": "#191921",
        "chrome_fg": "#d6d6df",
        "muted": "#8a8a98",
        "editor_bg": "#202027",
        "editor_fg": "#e2e2ea",
        "placeholder": "#7a7a88",
        "button_hover": "#3a2f5c",
        "accent": "#7a63c4",
        "sel_bg": "#6a53a6",
        "sel_fg": "#ffffff",
        "scrollbar": "#55556a",
        "scrollbar_hover": "#8a8aa2",
        "surface": "#1e1e28",       # elevated panels (emoji/glyph)
        "border": "rgba(160,150,205,0.12)",  # soft, low-contrast hairline
        "glyph_fg": "#d6d6df",
        "glyph_fg_hover": "#ffffff",
        "cosmic": False,
    },
    "Light Mode": {
        "chrome_top": "#fbfbfe",
        "chrome_bottom": "#ececf3",
        "chrome_fg": "#26262c",
        "muted": "#7a7a86",
        "editor_bg": "#ffffff",
        "editor_fg": "#1c1c22",
        "placeholder": "#9a9aa6",
        "button_hover": "#e3e1ef",
        "accent": "#8a74d6",
        "sel_bg": "#c8bbef",
        "sel_fg": "#1c1c22",
        "scrollbar": "#c4c4d0",
        "scrollbar_hover": "#9a9aac",
        "surface": "#f4f4f9",
        "border": "rgba(40,30,70,0.12)",
        "glyph_fg": "#26262c",
        "glyph_fg_hover": "#111114",
        "cosmic": False,
    },
    "Cosmic Mode": {
        "chrome_top": "#151a38",
        "chrome_bottom": "#0a0c1e",
        "chrome_fg": "#ffffff",  # soft white option text on the dark panels
        "muted": "#9a92c4",
        "editor_bg": "#111226",  # fallback behind the painted scene
        "editor_fg": "#ece8fb",
        "placeholder": "#8f88bf",
        "button_hover": "#282162",
        "accent": "#6a56b0",
        "sel_bg": "#6d5aa8",
        "sel_fg": "#ffffff",
        "scrollbar": "#493184",
        "scrollbar_hover": "#a174d6",
        "surface": "#141634",
        "border": "rgba(140,120,215,0.16)",
        "glyph_fg": "#c9c0e4",   # pale lavender glyphs
        "glyph_fg_hover": "#ffffff",
        "cosmic": True,
    },
    "Pastel Moon": {
        "chrome_top": "#FFF8FD",
        "chrome_bottom": "#F6E2F8",
        "chrome_fg": "#5B185C",       # readable plum on the pale panels
        "muted": "#9A5B98",
        "editor_bg": "#FFFEFF",
        "editor_fg": "#5B185C",
        "placeholder": "#D779B4",
        "button_hover": "#F7DDF1",
        "accent": "#F0A6D6",          # soft pastel pink for active/selected states
        "sel_bg": "#F2C9E8",
        "sel_fg": "#5B185C",
        "scrollbar": "#E6B4DD",
        "scrollbar_hover": "#CE7FBE",
        "surface": "#FCEFFC",         # emoji/glyph strips, inactive tabs
        "border": "#EDC5E6",
        "glyph_fg": "#C84C9A",        # rich rose-pink glyphs
        "glyph_fg_hover": "#9F4CC6",
        "cosmic": False,
        # Pastel-Moon extras (ignored by the other themes):
        "panel_cards": True,          # double-outlined, gapped panel "cards"
        "panel_line": "#DCA7D6",      # soft orchid panel outline
        "window_base": "#EFD9F2",     # fallback behind the painted backdrop
        "starfield": True,            # paint a gradient + star backdrop
        "window_gradient": [          # horizontal sky behind the panels
            (0.0, "#FBEDF6"),
            (0.55, "#F0A8DF"),
            (1.0, "#C6A6E8"),
        ],
    },
}

# Column dividers default to a theme's glyph colour and follow theme changes.
# A user who picks their own column colour should keep it — so theme-recolouring
# only touches dividers still showing one of these theme defaults (compared by
# RGB, since saved HTML drops the alpha the live dividers use).
_THEME_GLYPH_RGBS = {
    (QColor(t["glyph_fg"]).red(), QColor(t["glyph_fg"]).green(), QColor(t["glyph_fg"]).blue())
    for t in THEMES.values()
}


# Swatches shown in the colour buttons' dropdown palette (6 per row).
def _build_color_palette():
    """A tasteful grid of swatches: a greyscale column plus vivid hues laid out
    in light->dark tiers, so the common 'main' colours are visible at a glance.
    Row-major, COLOR_PALETTE_COLS per row."""
    greys = ["#FFFFFF", "#CCCCCC", "#999999", "#666666", "#333333", "#000000"]
    hues = [0, 20, 40, 90, 140, 165, 190, 215, 250, 280, 320]  # degrees
    tiers = [  # (saturation, value) from light tints down to dark shades
        (0.25, 1.00),
        (0.50, 1.00),
        (0.80, 0.96),
        (1.00, 0.82),
        (1.00, 0.58),
        (1.00, 0.38),
    ]
    palette = []
    for row, (s, v) in enumerate(tiers):
        palette.append(greys[row])
        for hue in hues:
            palette.append(QColor.fromHsvF((hue % 360) / 360.0, s, v).name().upper())
    return palette


COLOR_PALETTE_COLS = 12
COLOR_PALETTE = _build_color_palette()


class HorizontalScrollArea(QScrollArea):
    """A scroll area whose mouse wheel scrolls sideways, never up/down."""

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        # Use whichever wheel axis moved; most mice only report vertical.
        delta = event.angleDelta().y() or event.angleDelta().x()
        bar.setValue(bar.value() - delta)
        event.accept()


class ColorWheel(QWidget):
    """A round hue ring with an inner saturation/value square.

    Drag on the outer ring to choose a hue; drag in the inner square to choose
    saturation (left->right) and brightness (top->bottom).  Emits colorChanged
    on every change.  Both round *and* precise — the ring is pretty, the square
    makes it easy to land an exact shade.
    """

    colorChanged = pyqtSignal(QColor)

    def __init__(self, parent=None, diameter=210):
        super().__init__(parent)
        self._d = diameter
        self.setFixedSize(diameter, diameter)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self._h = 0.0  # hue 0..1
        self._s = 1.0  # saturation 0..1
        self._v = 1.0  # value/brightness 0..1
        self._drag = None  # 'ring' | 'square' | None
        self._ring = max(16, diameter // 9)  # ring thickness

    # -- geometry --
    def _center(self):
        return QPointF(self._d / 2, self._d / 2)

    def _radii(self):
        outer = self._d / 2 - 2
        return outer, outer - self._ring

    def _square_rect(self):
        _, inner = self._radii()
        side = inner * math.sqrt(2) - 4  # largest square that fits the inner circle
        c = self._center()
        return QRectF(c.x() - side / 2, c.y() - side / 2, side, side)

    # -- colour --
    def color(self):
        return QColor.fromHsvF(self._h, self._s, self._v)

    def setColor(self, color):
        if color is None or not color.isValid():
            return
        h, s, v, _ = color.getHsvF()
        if h < 0:  # greys have no hue — keep the ring where it is
            h = self._h
        self._h, self._s, self._v = h, s, v
        self.update()

    # -- painting --
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self._center()
        outer, inner = self._radii()
        mid = (outer + inner) / 2

        grad = QConicalGradient(c, 0)
        for i in range(7):
            t = i / 6
            grad.setColorAt(min(t, 0.999999), QColor.fromHsvF(t % 1.0, 1.0, 1.0))
        p.setPen(QPen(QBrush(grad), self._ring))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, mid, mid)

        sq = self._square_rect()
        base = QColor.fromHsvF(self._h, 1.0, 1.0)
        hgrad = QLinearGradient(sq.topLeft(), sq.topRight())
        hgrad.setColorAt(0.0, QColor("#ffffff"))
        hgrad.setColorAt(1.0, base)
        p.fillRect(sq, QBrush(hgrad))
        vgrad = QLinearGradient(sq.topLeft(), sq.bottomLeft())
        vgrad.setColorAt(0.0, QColor(0, 0, 0, 0))
        vgrad.setColorAt(1.0, QColor(0, 0, 0, 255))
        p.fillRect(sq, QBrush(vgrad))

        ang = math.radians(self._h * 360.0)
        self._marker(p, QPointF(c.x() + mid * math.cos(ang), c.y() - mid * math.sin(ang)), 7)
        self._marker(p, QPointF(sq.left() + self._s * sq.width(),
                                sq.top() + (1 - self._v) * sq.height()), 6)
        p.end()

    def _marker(self, p, pos, r):
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 180), 3))
        p.drawEllipse(pos, r, r)
        p.setPen(QPen(QColor(255, 255, 255, 235), 1.5))
        p.drawEllipse(pos, r, r)

    # -- interaction --
    def mousePressEvent(self, event):
        self._handle(event.position(), press=True)

    def mouseMoveEvent(self, event):
        if self._drag:
            self._handle(event.position(), press=False)

    def mouseReleaseEvent(self, event):
        self._drag = None

    def _handle(self, pos, press):
        c = self._center()
        dx, dy = pos.x() - c.x(), pos.y() - c.y()
        dist = math.hypot(dx, dy)
        outer, inner = self._radii()
        sq = self._square_rect()
        if press:
            if inner <= dist <= outer + 2:
                self._drag = "ring"
            elif sq.contains(pos) or dist < inner:
                self._drag = "square"
            else:
                self._drag = "ring"
        if self._drag == "ring":
            self._h = (math.degrees(math.atan2(-dy, dx)) % 360.0) / 360.0
            # A hue is invisible on a near-grey (or near-black) colour, so the
            # ring would seem to do nothing.  Give it life so picking a hue
            # actually shows that colour — people can still soften it in the square.
            if self._s < 0.1:
                self._s = 1.0
            if self._v < 0.1:
                self._v = 1.0
        elif self._drag == "square":
            self._s = min(1.0, max(0.0, (pos.x() - sq.left()) / sq.width()))
            self._v = min(1.0, max(0.0, 1 - (pos.y() - sq.top()) / sq.height()))
        self.update()
        self.colorChanged.emit(self.color())


class ColorPickerDialog(QDialog):
    """MoonScribe's own themed colour picker: quick swatches + a round hue ring
    with an inner square + a hex box + recent colours.  Reused by every picker
    (text, highlight, column colour), in place of the stock system dialog."""

    def __init__(self, parent, title, theme, initial, swatches, recents):
        super().__init__(parent)
        self.setWindowTitle(title)
        self._color = QColor(initial) if initial and initial.isValid() else QColor("#000000")
        self.setStyleSheet(
            f"QDialog {{ background: {theme['chrome_bottom']}; }}"
            f"QLabel {{ color: {theme['chrome_fg']}; background: transparent; }}"
            f"QLabel#cpSection {{ color: {theme['muted']}; font-weight: bold; }}"
            f"QLineEdit {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 4px 6px; }}"
            f"QPushButton {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 5px 16px; }}"
            f"QPushButton:hover {{ background: {theme['button_hover']}; }}"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(16)
        self._wheel = ColorWheel(self, diameter=210)
        self._wheel.setColor(self._color)
        self._wheel.colorChanged.connect(self._on_wheel)
        top.addWidget(self._wheel)

        side = QVBoxLayout()
        side.setSpacing(10)
        self._preview = QFrame()
        self._preview.setObjectName("cpPreview")
        self._preview.setFixedSize(156, 48)
        side.addWidget(self._preview)

        hexrow = QHBoxLayout()
        hexrow.setSpacing(6)
        hexrow.addWidget(QLabel("Hex"))
        self._hex = QLineEdit()
        self._hex.setMaxLength(7)
        self._hex.setFixedWidth(104)
        self._hex.editingFinished.connect(self._on_hex)
        hexrow.addWidget(self._hex)
        hexrow.addStretch(1)
        side.addLayout(hexrow)

        if recents:
            lab = QLabel("Recent")
            lab.setObjectName("cpSection")
            side.addWidget(lab)
            side.addLayout(self._swatch_grid(recents[:16], cols=8, size=20))
        side.addStretch(1)
        top.addLayout(side)
        outer.addLayout(top)

        lab = QLabel("Palette")
        lab.setObjectName("cpSection")
        outer.addWidget(lab)
        outer.addLayout(self._swatch_grid(swatches, cols=COLOR_PALETTE_COLS, size=18))

        btnrow = QHBoxLayout()
        btnrow.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        btnrow.addWidget(cancel)
        btnrow.addWidget(ok)
        outer.addLayout(btnrow)

        self._sync(self._color)

    def _swatch_grid(self, colors, cols, size):
        grid = QGridLayout()
        grid.setSpacing(4)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, hexc in enumerate(colors):
            b = QToolButton()
            b.setFixedSize(size, size)
            b.setToolTip(hexc)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                f"QToolButton {{ background: {hexc};"
                " border: 1px solid rgba(130,130,130,0.5); border-radius: 4px; }"
                "QToolButton:hover { border: 2px solid #ffffff; }"
            )
            b.clicked.connect(lambda _=False, c=hexc: self._pick(QColor(c)))
            grid.addWidget(b, i // cols, i % cols)
        return grid

    def _pick(self, color):
        self._wheel.setColor(color)
        self._sync(color)

    def _on_wheel(self, color):
        self._sync(color)

    def _on_hex(self):
        text = self._hex.text().strip()
        if text and not text.startswith("#"):
            text = "#" + text
        c = QColor(text)
        if c.isValid():
            self._wheel.setColor(c)
            self._sync(c)
        else:
            self._hex.setText(self._color.name().upper())

    def _sync(self, color):
        # Keep the swatch preview AND the hex box in step with the colour at all
        # times.  (The hex box must never lag: it keeps focus while the wheel is
        # dragged, and its editingFinished on OK would otherwise write a stale
        # value back over the colour the user just picked.)
        self._color = QColor(color)
        self._preview.setStyleSheet(
            f"#cpPreview {{ background: {color.name()};"
            " border: 1px solid rgba(130,130,130,0.6); border-radius: 8px; }"
        )
        if self._hex.text().upper() != color.name().upper():
            self._hex.setText(color.name().upper())

    def selected_color(self):
        return self._color

    @staticmethod
    def get_color(parent, title, theme, initial, swatches, recents):
        dlg = ColorPickerDialog(parent, title, theme, initial, swatches, recents)
        if dlg.exec():
            return dlg.selected_color()
        return QColor()  # invalid == cancelled


class FlowLayout(QLayout):
    """A layout that lays its items left-to-right and wraps onto new rows when
    it runs out of width — so the tab strip can stack tabs instead of scrolling."""

    def __init__(self, parent=None, margin=2, hspacing=4, vspacing=4):
        super().__init__(parent)
        self._items = []
        self._hspace = hspacing
        self._vspace = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        right = rect.right() - m.right()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            w, h = hint.width(), hint.height()
            if x + w > right and line_h > 0:  # wrap to next row
                x = rect.x() + m.left()
                y = y + line_h + self._vspace
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x = x + w + self._hspace
            line_h = max(line_h, h)
        return y + line_h + m.bottom() - rect.y()


_TAB_MIME = "application/x-moonscribe-tab"


class _TabChip(QWidget):
    """One wrapping-tab button: a label plus a × close, draggable to reorder.

    Thin on purpose — it calls back into the owning MoonScribe for selecting,
    closing, renaming and reordering, keeping all tab logic in one place.
    """

    def __init__(self, owner, editor):
        super().__init__()
        self._owner = owner
        self.editor = editor
        self._press = None
        self._dragging = False
        self.setObjectName("tabChip")
        # A plain QWidget ignores a stylesheet background/border unless told to
        # paint a styled background — without this the chip's pill never drew.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 4, 6, 4)
        lay.setSpacing(6)
        self._label = QLabel()
        self._label.setObjectName("tabChipLabel")
        lay.addWidget(self._label)
        self._close = QToolButton()
        self._close.setObjectName("tabClose")
        self._close.setAutoRaise(True)
        self._close.setFixedSize(16, 16)
        self._close.setIconSize(QSize(10, 10))
        self._close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close.setToolTip("Close tab")
        self._close.clicked.connect(
            lambda: self._owner._close_tab(self._owner.tabs.indexOf(self.editor))
        )
        lay.addWidget(self._close)

    def set_text(self, text):
        self._label.setText(text)

    def set_close_icon(self, icon):
        self._close.setIcon(icon)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            self._dragging = False

    def mouseMoveEvent(self, event):
        if self._press is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if (event.position().toPoint() - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        self._dragging = True
        self._owner._tab_drag_source = self
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_TAB_MIME, b"1")
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.exec(Qt.DropAction.MoveAction)
        self._press = None
        self._dragging = False

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self._press is not None and not self._dragging):
            self._owner.tabs.setCurrentIndex(self._owner.tabs.indexOf(self.editor))
        self._press = None
        self._dragging = False

    def contextMenuEvent(self, event):
        self._owner._tab_chip_context(self, event.globalPos())

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(_TAB_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(_TAB_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):
        src = getattr(self._owner, "_tab_drag_source", None)
        if src is not None and src is not self:
            after = event.position().x() > self.width() / 2
            self._owner._reorder_tab(src.editor, self.editor, after)
        event.acceptProposedAction()


class _TabStrip(QWidget):
    """Hosts the tab chips in a wrapping FlowLayout and reports its own height so
    the row(s) of tabs push the editor down instead of scrolling off sideways."""

    def __init__(self, owner):
        super().__init__()
        self._owner = owner
        self.setObjectName("tabStrip")
        # Transparent so the window's themed backdrop shows through, like the
        # emoji/glyph strips (the chips carry their own surface colour).  A
        # themed bottom border (set in _apply_theme) divides the tabs from the
        # writing area.  WA_StyledBackground lets that border actually paint.
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("#tabStrip { background: transparent; }")
        self.flow = FlowLayout(self, margin=4, hspacing=5, vspacing=5)
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAcceptDrops(True)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.flow.heightForWidth(width)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(_TAB_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(_TAB_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event):
        # Dropped on empty space (not on a chip) → move the tab to the end.
        src = getattr(self._owner, "_tab_drag_source", None)
        if src is not None:
            self._owner._reorder_tab(src.editor, None, True)
        event.acceptProposedAction()


def image_to_html(image, max_width=620):
    """Return an <img> data-URI fragment for a QImage, scaled to max_width.

    Embeds the picture in the document itself (base64) so notes stay portable.
    Shared by Insert Image and paste/drop.
    """
    if image is None or image.isNull():
        return None
    if image.width() > max_width:
        image = image.scaledToWidth(max_width, Qt.TransformationMode.SmoothTransformation)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    encoded = bytes(buffer.data().toBase64()).decode("ascii")
    return f'<img src="data:image/png;base64,{encoded}" width="{image.width()}" />'


def normalize_pasted_font_sizes(doc, start, end, keep_point_size=False):
    """Make pasted font sizes editable across [start, end).

    Pasted web/ChatGPT content sizes text in two ways Qt's text layout honours
    *over* the size control, so changing the size seems to do nothing:
      - a PIXEL size (FontPixelSize) from inline CSS like `font-size:24px`, and
      - a relative HEADING bump (FontSizeAdjustment) from <h1>..<h6> tags.
    Both override an explicit point size. This converts each affected run to a
    plain POINT size (keeping the same on-screen size: px -> pt at 96 dpi is
    *0.75; a heading's rendered size is read straight from the font) and drops
    those two properties, so the text responds to the size control again.

    With keep_point_size=True, an existing point size is left untouched (so a
    size the user just applied wins) and only the two overrides are cleared.
    """
    if end <= start:
        return
    pixel_prop = QTextFormat.Property.FontPixelSize
    adjust_prop = QTextFormat.Property.FontSizeAdjustment
    changes = []  # collect first (editing while iterating fragments is unsafe)
    block = doc.findBlock(start)
    while block.isValid() and block.position() < end:
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            lo = max(frag.position(), start)
            hi = min(frag.position() + frag.length(), end)
            if lo < hi:
                fmt = frag.charFormat()
                if fmt.hasProperty(pixel_prop) or fmt.hasProperty(adjust_prop):
                    new_fmt = QTextCharFormat(fmt)
                    new_fmt.clearProperty(pixel_prop)
                    new_fmt.clearProperty(adjust_prop)
                    if not keep_point_size:
                        # The run's actual on-screen size, with the heading bump
                        # and/or pixel size already resolved in.
                        effective = fmt.font().pointSizeF()
                        if effective <= 0 and fmt.hasProperty(pixel_prop):
                            px = fmt.property(pixel_prop)
                            if isinstance(px, (int, float)) and px > 0:
                                effective = px * 0.75
                        if effective > 0:
                            new_fmt.setFontPointSize(round(effective, 1))
                    changes.append((lo, hi, new_fmt))
            it += 1
        block = block.next()
    if not changes:
        return
    editor_cursor = QTextCursor(doc)
    editor_cursor.beginEditBlock()
    for lo, hi, new_fmt in changes:
        run = QTextCursor(doc)
        run.setPosition(lo)
        run.setPosition(hi, QTextCursor.MoveMode.KeepAnchor)
        run.setCharFormat(new_fmt)
    editor_cursor.endEditBlock()


class FormatKeepingTextEdit(QTextEdit):
    """A QTextEdit that keeps the current character format across Enter.

    Qt resets the char format to the document default when you press Enter on an
    already-empty line, which made typing after a blank line snap back to the
    default font/size (the "hit Enter twice → back to default font" bug).
    Capturing the format before the keystroke and restoring it after keeps your
    font/size going, even across blank lines.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Format-only multi-select: extra text ranges the user Ctrl-drags to
        # format several pieces at once (e.g. a handful of titles).  Stored as
        # (start, end) document positions — safe to keep because formatting never
        # changes the text length, so the positions stay valid across applies.
        self._multi_ranges = []
        self._multi_dragging = False

    def keyPressEvent(self, event):
        # Editing the text would move the stored positions, so any real edit
        # ends a multi-selection first (Escape cancels it outright).
        if self._multi_ranges:
            if event.key() == Qt.Key.Key_Escape:
                self._clear_multi()
                return
            mods = event.modifiers()
            edits = event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) or (
                bool(event.text())
                and not (mods & (Qt.KeyboardModifier.ControlModifier
                                 | Qt.KeyboardModifier.AltModifier
                                 | Qt.KeyboardModifier.MetaModifier))
            )
            if edits:
                self._clear_multi()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            fmt = self.currentCharFormat()
            super().keyPressEvent(event)
            self.setCurrentCharFormat(fmt)
        else:
            super().keyPressEvent(event)

    def mouseMoveEvent(self, event):
        """Keep a drag-selection inside the column it started in.

        In a columns layout (a table), Qt would otherwise select whole cells
        once the drag crosses a column boundary. If the selection began inside a
        column, clamp the moving end back into that column so each column selects
        independently.
        """
        super().mouseMoveEvent(event)
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return
        doc = self.document()
        anchor = QTextCursor(doc)
        anchor.setPosition(cursor.anchor())
        table = anchor.currentTable()
        if table is None:
            return  # selection didn't start in a columns block
        cell = table.cellAt(anchor)
        first = cell.firstCursorPosition().position()
        last = cell.lastCursorPosition().position()
        if first <= cursor.position() <= last:
            return  # still inside the starting column
        clamped = max(first, min(last, cursor.position()))
        fixed = QTextCursor(doc)
        fixed.setPosition(cursor.anchor())
        fixed.setPosition(clamped, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(fixed)

    # ---- Format-only multi-select (Ctrl+drag) ------------------------------
    def mousePressEvent(self, event):
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if event.button() == Qt.MouseButton.LeftButton and ctrl:
            # Begin an ADDITIONAL selection, keeping the ranges gathered so far.
            # If this is the first Ctrl-drag, fold the current normal selection
            # in as range #1 so it isn't lost.
            if not self._multi_ranges:
                cur = self.textCursor()
                if cur.hasSelection():
                    self._multi_ranges.append(
                        (cur.selectionStart(), cur.selectionEnd())
                    )
            self._multi_dragging = True
            super().mousePressEvent(event)
            self._repaint_multi()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._clear_multi()  # a plain click returns to normal editing
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if self._multi_dragging:
            self._multi_dragging = False
            cur = self.textCursor()
            if cur.hasSelection():
                rng = (cur.selectionStart(), cur.selectionEnd())
                if rng not in self._multi_ranges:
                    self._multi_ranges.append(rng)
            # Collapse the live selection so every range shows uniformly through
            # the extra-selection highlight (no double-paint of the last one).
            collapsed = self.textCursor()
            collapsed.clearSelection()
            self.setTextCursor(collapsed)
            self._repaint_multi()

    def has_multi(self):
        return bool(self._multi_ranges)

    def _repaint_multi(self):
        """Highlight every stored range like a normal selection."""
        selections = []
        if self._multi_ranges:
            pal = self.palette()
            bg = pal.color(QPalette.ColorRole.Highlight)
            fg = pal.color(QPalette.ColorRole.HighlightedText)
            doc = self.document()
            for start, end in self._multi_ranges:
                cursor = QTextCursor(doc)
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                fmt = QTextCharFormat()
                fmt.setBackground(bg)
                fmt.setForeground(fg)
                sel = QTextEdit.ExtraSelection()
                sel.cursor = cursor
                sel.format = fmt
                selections.append(sel)
        self.setExtraSelections(selections)

    def _clear_multi(self):
        self._multi_dragging = False
        if self._multi_ranges:
            self._multi_ranges = []
        self.setExtraSelections([])

    def canInsertFromMimeData(self, source):
        return source.hasImage() or super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):
        """Paste (or drop) an image straight into the note, embedded."""
        if source.hasImage():
            image = source.imageData()
            if isinstance(image, QImage):
                html = image_to_html(image)
                if html:
                    self.textCursor().insertHtml(html)
                    return
        if source.hasUrls():
            for url in source.urls():
                if url.isLocalFile():
                    dropped = QImage(url.toLocalFile())
                    if not dropped.isNull():
                        html = image_to_html(dropped)
                        if html:
                            self.textCursor().insertHtml(html)
                            return
        # Normal (text/HTML) paste. Remember where it lands so we can convert any
        # pasted pixel font-sizes into editable point sizes right after.
        start = self.textCursor().selectionStart()
        super().insertFromMimeData(source)
        end = self.textCursor().position()
        if end > start:
            normalize_pasted_font_sizes(self.document(), start, end)


class BrandingLabel(QWidget):
    """Custom-painted footer branding:  🌙 MoonScribe | tagline.

    "MoonScribe" is drawn in the bundled Allura script with a left-to-right
    lavender gradient and a soft (non-blurry) glow; the crescent shares the same
    palette.  Painting it ourselves keeps the gradient crisp at any scale.
    """

    GRAD_START = "#f2c4fb"   # light highlight
    GRAD_MID = "#c39ae2"     # main lavender
    GRAD_END = "#b48cd5"     # darker end
    GLOW = "#c089ea"
    DIVIDER = "#8976c6"
    TAGLINE = "#9183c3"

    MOON_GAP = 8      # space between crescent and logo
    DIV_GAP = 14      # space on each side of the divider
    PAD = 6           # left/right breathing room

    def __init__(self):
        super().__init__()
        self._logo_text = "MoonScribe"
        self._tag_text = "A calm space for your thoughts."

        # Allura is naturally slanted, so no extra italic and a normal weight.
        self._logo_font = QFont(LOGO_FONT_FAMILY)
        self._logo_font.setPixelSize(30)
        self._logo_font.setWeight(QFont.Weight.Normal)

        self._tag_font = QFont("Segoe UI")
        self._tag_font.setPixelSize(15)
        self._tag_font.setItalic(True)

    def _moon_diameter(self):
        return QFontMetricsF(self._logo_font).ascent() * 0.92

    def sizeHint(self):
        lm = QFontMetricsF(self._logo_font)
        tm = QFontMetricsF(self._tag_font)
        width = (
            self.PAD
            + self._moon_diameter() + self.MOON_GAP
            + lm.horizontalAdvance(self._logo_text)
            + self.DIV_GAP + self.DIV_GAP
            + tm.horizontalAdvance(self._tag_text)
            + self.PAD
        )
        height = max(lm.height(), tm.height(), self._moon_diameter()) + 8
        return QSize(int(width) + 2, int(height))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        mid = self.height() / 2.0
        x = float(self.PAD)

        moon_d = self._moon_diameter()
        self._paint_moon(painter, x, mid, moon_d)
        x += moon_d + self.MOON_GAP

        lm = QFontMetricsF(self._logo_font)
        logo_w = lm.horizontalAdvance(self._logo_text)
        logo_baseline = mid + (lm.ascent() - lm.descent()) / 2.0
        self._paint_logo(painter, x, logo_baseline, logo_w)
        x += logo_w + self.DIV_GAP

        tm = QFontMetricsF(self._tag_font)
        div_h = tm.ascent() * 0.95
        pen = QPen(QColor(self.DIVIDER))
        pen.setWidthF(1.4)
        painter.setPen(pen)
        painter.drawLine(QPointF(x, mid - div_h / 2), QPointF(x, mid + div_h / 2))
        x += self.DIV_GAP

        painter.setFont(self._tag_font)
        painter.setPen(QColor(self.TAGLINE))
        tag_baseline = mid + (tm.ascent() - tm.descent()) / 2.0
        painter.drawText(QPointF(x, tag_baseline), self._tag_text)
        painter.end()

    def _lavender(self, x0, x1):
        grad = QLinearGradient(x0, 0, x1, 0)
        grad.setColorAt(0.0, QColor(self.GRAD_START))
        grad.setColorAt(0.5, QColor(self.GRAD_MID))
        grad.setColorAt(1.0, QColor(self.GRAD_END))
        return grad

    def _paint_logo(self, painter, x, baseline, width):
        painter.setFont(self._logo_font)
        # Soft halo: the same text behind, faint and lightly offset — a gentle
        # glow rather than a blur.
        glow = QColor(self.GLOW)
        glow.setAlpha(38)
        painter.setPen(glow)
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0)):
            painter.drawText(QPointF(x + dx, baseline + dy), self._logo_text)
        # Left-to-right lavender gradient fill.
        painter.setPen(QPen(QBrush(self._lavender(x, x + width)), 0))
        painter.drawText(QPointF(x, baseline), self._logo_text)

    def _paint_moon(self, painter, x, mid, diameter):
        r = diameter / 2.0
        cx, cy = x + r, mid
        outer = QPainterPath()
        outer.addEllipse(QPointF(cx, cy), r, r)
        inner = QPainterPath()
        inner.addEllipse(QPointF(cx + r * 0.55, cy - r * 0.22), r, r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self._lavender(x, x + diameter)))
        painter.drawPath(outer.subtracted(inner))


# Font model roles shared by the chooser's list, delegate, and filtering.
_FONT_FAMILY_ROLE = Qt.ItemDataRole.UserRole
_FONT_FAV_ROLE = Qt.ItemDataRole.UserRole + 1


_FONT_MONO_ROLE = Qt.ItemDataRole.UserRole + 2


def _custom_fonts_dir():
    """Where imported (.ttf/.otf) fonts are copied so they persist & reload."""
    base = QStandardPaths.writableLocation(
        QStandardPaths.StandardLocation.AppDataLocation
    )
    path = os.path.join(base, "fonts")
    os.makedirs(path, exist_ok=True)
    return path


class _FontRowDelegate(QStyledItemDelegate):
    """Paints a font-chooser row: a rounded pill, the name in its own face, and
    a ★ on the right (gold = favorite)."""

    STAR_W = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fg = "#e2e2ea"
        self._sel_bg = "#6a53a6"
        self._sel_fg = "#ffffff"
        self._hover_bg = "#3a2f5c"
        self._row_bg = "#1e1e28"

    def set_theme(self, fg, sel_bg, sel_fg, hover_bg, row_bg):
        self._fg, self._sel_bg, self._sel_fg = fg, sel_bg, sel_fg
        self._hover_bg, self._row_bg = hover_bg, row_bg

    PREVIEW_PX = 21  # target preview size; scaled down per font so nothing clips

    def sizeHint(self, option, index):
        return QSize(0, 52)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        bg = self._sel_bg if selected else (self._hover_bg if hover else self._row_bg)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(QRectF(r.adjusted(3, 3, -3, -3)), 8, 8)
        # font name, previewed in its own face, large but scaled to never clip
        text_rect = r.adjusted(18, 0, -self.STAR_W, 0)
        painter.setPen(QColor(self._sel_fg if selected else self._fg))
        preview = index.data(Qt.ItemDataRole.FontRole)
        font = QFont(preview) if preview is not None else QFont()
        font.setPixelSize(self.PREVIEW_PX)
        avail = r.height() - 14  # leave vertical breathing room
        fm = QFontMetricsF(font)
        if fm.height() > avail:  # tall script/decorative face — shrink to fit
            font.setPixelSize(max(12, int(self.PREVIEW_PX * avail / fm.height())))
            fm = QFontMetricsF(font)
        painter.setFont(font)
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            fm.elidedText(name, Qt.TextElideMode.ElideRight, text_rect.width()),
        )
        # favorite star
        is_fav = bool(index.data(_FONT_FAV_ROLE))
        star_font = QFont()
        star_font.setPointSize(12)
        painter.setFont(star_font)
        painter.setPen(QColor("#e8c06a") if is_fav else QColor("#8a8a98"))
        star_rect = QRect(r.right() - self.STAR_W, r.top(), self.STAR_W, r.height())
        painter.drawText(star_rect, Qt.AlignmentFlag.AlignCenter,
                         "\N{BLACK STAR}" if is_fav else "\N{WHITE STAR}")
        painter.restore()


class _FontListView(QListView):
    """The chooser's right-hand font list.  Splits a click into 'toggle the
    star' (right edge) vs 'pick this font', and surfaces right-click."""

    starClicked = pyqtSignal(QModelIndex)
    rowPicked = pyqtSignal(QModelIndex)
    rowContext = pyqtSignal(QModelIndex, QPoint)

    def mouseReleaseEvent(self, event):
        idx = self.indexAt(event.position().toPoint())
        if idx.isValid() and event.button() == Qt.MouseButton.LeftButton:
            if event.position().toPoint().x() >= self.viewport().width() - _FontRowDelegate.STAR_W:
                self.starClicked.emit(idx)
                return
            self.rowPicked.emit(idx)
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        idx = self.indexAt(event.pos())
        if idx.isValid():
            self.rowContext.emit(idx, event.globalPos())


class _FontFilterProxy(QSortFilterProxyModel):
    def __init__(self, chooser):
        super().__init__(chooser)
        self._chooser = chooser

    def filterAcceptsRow(self, row, parent):
        idx = self.sourceModel().index(row, 0)
        return self._chooser._accepts(idx)

    def lessThan(self, left, right):
        c = self._chooser
        lf = self.sourceModel().data(left, _FONT_FAMILY_ROLE) or ""
        rf = self.sourceModel().data(right, _FONT_FAMILY_ROLE) or ""
        # Recent defaults to most-recently-used order; everything else is A–Z.
        if c._filter == ("recent",) and c._sort_mode == "smart":
            order = c._recent_order()
            return order.get(lf, 1 << 30) < order.get(rf, 1 << 30)
        return lf.lower() < rf.lower()


class _CollectionTile(QFrame):
    """A compact rounded collection tile: icon · name · count (count right)."""

    clicked = pyqtSignal()
    context = pyqtSignal(QPoint)

    def __init__(self, name, count, icon, show_count=True, chevron=False, max_name_w=None):
        super().__init__()
        self.setObjectName("fontTile")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(name)  # full name on hover (names may be truncated)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 7, 12, 7)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(icon.pixmap(15, 15))
        nm = QLabel(name)
        nm.setObjectName("fontTileName")
        if max_name_w is not None:
            nm.setText(QFontMetricsF(nm.font()).elidedText(
                name, Qt.TextElideMode.ElideRight, max_name_w))
        kids = [ic, nm]
        lay.addWidget(ic)
        lay.addWidget(nm)
        lay.addStretch(1)
        if show_count:
            ct = QLabel(str(count))
            ct.setObjectName("fontTileCount")
            lay.addWidget(ct)
            kids.append(ct)
        if chevron:
            cv = QLabel("›")
            cv.setObjectName("fontTileChevron")
            lay.addWidget(cv)
            kids.append(cv)
        for w in kids:
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_selected(self, on):
        self.setProperty("selected", "true" if on else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def contextMenuEvent(self, event):
        self.context.emit(event.globalPos())


class FontChooser(QWidget):
    """Premium font chooser: a compact toolbar trigger that opens a themed
    panel — search, All/Favorites/Recent chips, a full-width starred font list,
    Collections as compact pills, and Add Fonts.  Applies fonts through the same path as
    before (so multi-selection formatting is untouched)."""

    fontSelected = pyqtSignal(str)
    favoriteToggled = pyqtSignal(str, bool)

    def __init__(self, owner):
        super().__init__()
        self._owner = owner
        self._current = ""
        self._search = ""
        self._filter = ("all",)
        self._sort_mode = "smart"  # "smart" = MRU for Recent, A–Z elsewhere
        self._panel = None
        self._families = self._load_families()

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._trigger = QToolButton()
        self._trigger.setObjectName("fontTrigger")
        self._trigger.setMinimumWidth(170)
        self._trigger.setCursor(Qt.CursorShape.PointingHandCursor)
        self._trigger.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self._trigger.clicked.connect(self.open_panel)
        lay.addWidget(self._trigger)
        self._style_trigger()

    # ---- families -----------------------------------------------------------
    def _load_families(self):
        return sorted(
            (f for f in QFontDatabase.families() if not f.startswith(("@", "."))),
            key=str.lower,
        )

    def refresh_families(self):
        self._families = self._load_families()
        if self._panel is not None:
            self._rebuild_source_model()

    def _recent_order(self):
        return {fam: i for i, fam in enumerate(self._owner._recent_fonts)}

    # ---- small theme-aware icons -------------------------------------------
    def _mk_icon(self, draw, size=16):
        scale = 2
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw(p, size * scale)
        p.end()
        return QIcon(pm)

    def _icon_search(self, color):
        def draw(p, s):
            pen = QPen(QColor(color))
            pen.setWidthF(s * 0.09)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.46, s * 0.46))
            p.drawLine(QPointF(s * 0.60, s * 0.60), QPointF(s * 0.84, s * 0.84))
        return self._mk_icon(draw)

    def _folder_path(self, s):
        path = QPainterPath()
        path.moveTo(s * 0.14, s * 0.32)
        path.lineTo(s * 0.42, s * 0.32)
        path.lineTo(s * 0.50, s * 0.42)
        path.lineTo(s * 0.86, s * 0.42)
        path.lineTo(s * 0.86, s * 0.80)
        path.lineTo(s * 0.14, s * 0.80)
        path.closeSubpath()
        return path

    def _icon_folder_plus(self, color):
        def draw(p, s):
            pen = QPen(QColor(color))
            pen.setWidthF(s * 0.075)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(self._folder_path(s))
            cx, cy, arm = s * 0.50, s * 0.61, s * 0.11
            p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
            p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
        return self._mk_icon(draw)

    def _icon_collection(self, color):
        def draw(p, s):
            pen = QPen(QColor(color))
            pen.setWidthF(s * 0.075)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(self._folder_path(s))
        return self._mk_icon(draw)

    def _icon_code(self, color):
        def draw(p, s):
            pen = QPen(QColor(color))
            pen.setWidthF(s * 0.08)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline([QPointF(s * 0.40, s * 0.28), QPointF(s * 0.22, s * 0.50),
                            QPointF(s * 0.40, s * 0.72)])
            p.drawPolyline([QPointF(s * 0.60, s * 0.28), QPointF(s * 0.78, s * 0.50),
                            QPointF(s * 0.60, s * 0.72)])
            p.drawLine(QPointF(s * 0.55, s * 0.24), QPointF(s * 0.45, s * 0.76))
        return self._mk_icon(draw)

    # ---- external API (compatible with the old combo) ----------------------
    def current_family(self):
        return self._current

    def set_current_family(self, family):
        self._current = family or ""
        self._trigger.setText(family or "Font")

    def set_lists(self, favorites, recents):
        # Favorites/recents live on the owner; the panel reads them live.
        if self._panel is not None:
            self._refresh_stars()

    # ---- theming ------------------------------------------------------------
    def _style_trigger(self):
        t = THEMES[self._owner._current_theme]
        self._trigger.setText(self._current or "Font")
        self._trigger.setStyleSheet(
            "QToolButton#fontTrigger {"
            f" background: {t['surface']}; color: {t['chrome_fg']};"
            f" border: 1px solid {t['border']}; border-radius: 8px;"
            " padding: 5px 10px; text-align: left; }"
            "QToolButton#fontTrigger:hover {"
            f" border: 1px solid {t['accent']}; }}"
        )

    def refresh_theme(self):
        self._style_trigger()
        if self._panel is not None:
            self._apply_panel_theme()
            self._rebuild_collections()

    # ---- panel open/close ---------------------------------------------------
    def open_panel(self):
        if self._panel is None:
            self._build_panel()
        self._apply_panel_theme()
        self._rebuild_collections()
        self._refresh_stars()
        self._reselect_chip()
        self._apply_filter()
        self._update_footer()
        panel = self._panel
        # Position just under the trigger, clamped to the screen.
        gp = self._trigger.mapToGlobal(QPoint(0, self._trigger.height() + 4))
        screen = QApplication.primaryScreen().availableGeometry()
        x = max(screen.left() + 6, min(gp.x(), screen.right() - panel.width() - 6))
        y = min(gp.y(), screen.bottom() - panel.height() - 6)
        panel.move(x, max(screen.top() + 6, y))
        panel.show()
        panel.raise_()
        panel.activateWindow()
        self._search_box.setFocus()

    def close_panel(self):
        if self._panel is not None:
            self._panel.hide()

    # ---- panel construction -------------------------------------------------
    def _build_panel(self):
        panel = QFrame(self)
        panel.setObjectName("fontPanel")
        panel.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        panel.setFixedSize(400, 724)
        panel.installEventFilter(self)
        root = QVBoxLayout(panel)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(9)

        header = QHBoxLayout()
        title = QLabel("Choose a Font")
        title.setObjectName("fontPanelTitle")
        close = QToolButton()
        close.setObjectName("fontPanelClose")
        close.setText("\N{MULTIPLICATION SIGN}")
        close.setCursor(Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.close_panel)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(close)
        root.addLayout(header)

        self._search_box = QLineEdit()
        self._search_box.setObjectName("fontSearch")
        self._search_box.setPlaceholderText("Search fonts…")
        self._search_box.setClearButtonEnabled(True)
        self._search_action = self._search_box.addAction(
            self._icon_search(THEMES[self._owner._current_theme]["muted"]),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self._search_box.textChanged.connect(self._on_search)
        root.addWidget(self._search_box)

        chips = QHBoxLayout()
        chips.setSpacing(7)
        self._chip_group = QButtonGroup(panel)
        self._chip_group.setExclusive(True)
        self._chip_all = self._make_chip("All Fonts", ("all",))
        self._chip_fav = self._make_chip("Favorites", ("favorites",))
        self._chip_recent = self._make_chip("Recent", ("recent",))
        for chip in (self._chip_all, self._chip_fav, self._chip_recent):
            chips.addWidget(chip, 1)  # equal share of the full width, no spacers
        self._chip_all.setChecked(True)
        root.addLayout(chips)

        # font list (full width)
        rhead = QHBoxLayout()
        self._list_title = QLabel("ALL FONTS")
        self._list_title.setObjectName("fontListTitle")
        self._sort_btn = QToolButton()
        self._sort_btn.setObjectName("fontListSort")
        self._sort_btn.setText("A–Z ↓")
        self._sort_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sort_btn.setToolTip("Toggle sort order")
        self._sort_btn.clicked.connect(self._toggle_sort)
        rhead.addWidget(self._list_title)
        rhead.addStretch(1)
        rhead.addWidget(self._sort_btn)
        root.addLayout(rhead)

        self._source = QStandardItemModel(self)
        self._proxy = _FontFilterProxy(self)
        self._proxy.setSourceModel(self._source)
        self._proxy.setDynamicSortFilter(True)
        self._proxy.sort(0)
        self._rebuild_source_model()
        self._list = _FontListView()
        self._list.setModel(self._proxy)
        self._list.setItemDelegate(_FontRowDelegate(self._list))
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._list.setUniformItemSizes(True)
        self._list.starClicked.connect(self._on_star_clicked)
        self._list.rowPicked.connect(self._on_row_picked)
        self._list.rowContext.connect(self._on_row_context)
        self._list.activated.connect(self._on_row_picked)  # keyboard Enter
        self._search_box.installEventFilter(self)
        self._list.installEventFilter(self)
        root.addWidget(self._list, 1)

        # My Collections heading (the New-collection tile is the creation control).
        root.addSpacing(7)  # a little breathing room above the heading
        clab = QLabel("MY COLLECTIONS")
        clab.setObjectName("fontSideHead")
        root.addWidget(clab)
        # Personal collections: a 2-column tile grid in a height-capped scroll
        # area (so lots of collections scroll without eating the font list).
        grid_host = QWidget()
        grid_host.setObjectName("fontCollGrid")
        self._collections_grid = QGridLayout(grid_host)
        self._collections_grid.setContentsMargins(0, 0, 0, 0)
        self._collections_grid.setSpacing(6)
        self._collections_grid.setColumnStretch(0, 1)
        self._collections_grid.setColumnStretch(1, 1)
        self._coll_scroll = QScrollArea()
        self._coll_scroll.setObjectName("fontCollScroll")
        self._coll_scroll.setWidget(grid_host)
        self._coll_scroll.setWidgetResizable(True)
        self._coll_scroll.setMaximumHeight(130)
        self._coll_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._coll_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Transparency is applied by scoped rules in the panel stylesheet (a bare
        # "background: transparent" here would cascade and blank the tiles).
        self._coll_scroll.setAutoFillBackground(False)
        self._coll_scroll.viewport().setAutoFillBackground(False)
        root.addWidget(self._coll_scroll)
        # Divider, then Monospace (a built-in filter) kept fixed at the bottom.
        div_a = QFrame()
        div_a.setObjectName("fontTileDivider")
        div_a.setFrameShape(QFrame.Shape.HLine)
        root.addWidget(div_a)
        self._mono_slot = QVBoxLayout()
        self._mono_slot.setContentsMargins(0, 0, 0, 0)
        root.addLayout(self._mono_slot)
        div_b = QFrame()
        div_b.setObjectName("fontTileDivider")
        div_b.setFrameShape(QFrame.Shape.HLine)
        root.addWidget(div_b)

        footer = QHBoxLayout()
        add_fonts = QToolButton()
        add_fonts.setObjectName("fontAddBtn")
        add_fonts.setText("\N{HEAVY PLUS SIGN}  Add Fonts")
        add_fonts.setCursor(Qt.CursorShape.PointingHandCursor)
        add_fonts.clicked.connect(self._add_fonts)
        self._footer_count = QLabel("")
        self._footer_count.setObjectName("fontFooterCount")
        footer.addWidget(add_fonts)
        footer.addStretch(1)
        footer.addWidget(self._footer_count)
        root.addLayout(footer)

        self._panel = panel

    def _make_chip(self, text, flt):
        chip = QToolButton()
        chip.setObjectName("fontChip")
        chip.setCheckable(True)
        chip.setText(text)
        chip.setMinimumHeight(26)
        chip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chip_group.addButton(chip)
        chip.clicked.connect(lambda: self._set_filter(flt))
        chip._filter = flt
        return chip

    # ---- model + filtering --------------------------------------------------
    def _rebuild_source_model(self):
        fav = {f.lower() for f in self._owner._fav_fonts}
        self._source.clear()
        for family in self._families:
            item = QStandardItem(family)
            item.setData(QFont(family), Qt.ItemDataRole.FontRole)
            item.setData(family, _FONT_FAMILY_ROLE)
            item.setData(family.lower() in fav, _FONT_FAV_ROLE)
            item.setData(QFontDatabase.isFixedPitch(family), _FONT_MONO_ROLE)
            self._source.appendRow(item)

    def _accepts(self, source_index):
        family = self._source.data(source_index, _FONT_FAMILY_ROLE)
        if not family:
            return False
        if self._search and self._search not in family.lower():
            return False
        kind = self._filter[0]
        if kind == "all":
            return True
        if kind == "favorites":
            return family in self._owner._fav_fonts
        if kind == "recent":
            return family in self._owner._recent_fonts
        if kind == "mono":
            return bool(self._source.data(source_index, _FONT_MONO_ROLE))
        if kind == "collection":
            return family in self._owner._font_collections.get(self._filter[1], [])
        return True

    def _on_search(self, text):
        self._search = text.strip().lower()
        self._proxy.invalidateFilter()
        self._update_footer()

    def _set_filter(self, flt):
        self._filter = flt
        # Keep chip / sidebar selection states consistent (one active filter).
        is_chip = flt in (("all",), ("favorites",), ("recent",))
        self._chip_group.setExclusive(False)
        for chip in (self._chip_all, self._chip_fav, self._chip_recent):
            chip.setChecked(is_chip and chip._filter == flt)
        self._chip_group.setExclusive(True)
        for tile in getattr(self, "_collection_tiles", []):
            tile.set_selected(getattr(tile, "_filter", None) == flt)
        self._apply_filter()

    def _apply_filter(self):
        titles = {"all": "ALL FONTS", "favorites": "FAVORITES",
                  "recent": "RECENT", "mono": "MONOSPACE"}
        kind = self._filter[0]
        self._list_title.setText(
            self._filter[1].upper() if kind == "collection" else titles.get(kind, "ALL FONTS")
        )
        self._update_sort_label()
        self._proxy.invalidate()  # re-filter AND re-sort (Recent MRU vs A–Z)
        self._update_footer()

    def _toggle_sort(self):
        self._sort_mode = "alpha" if self._sort_mode == "smart" else "smart"
        self._update_sort_label()
        self._proxy.invalidate()

    def _update_sort_label(self):
        if self._filter == ("recent",) and self._sort_mode == "smart":
            self._sort_btn.setText("Recent ↓")
        else:
            self._sort_btn.setText("A–Z ↓")

    def _reselect_chip(self):
        if self._filter in (("all",), ("favorites",), ("recent",)):
            {("all",): self._chip_all, ("favorites",): self._chip_fav,
             ("recent",): self._chip_recent}[self._filter].setChecked(True)

    def _update_footer(self):
        shown = self._proxy.rowCount()
        total = len(self._families)
        favs = len(self._owner._fav_fonts)
        if self._search or self._filter != ("all",):
            self._footer_count.setText(f"{shown} shown · {total} fonts")
        else:
            self._footer_count.setText(f"{total} fonts · {favs} favorites")

    # ---- stars / favorites --------------------------------------------------
    def _refresh_stars(self):
        fav = {f.lower() for f in self._owner._fav_fonts}
        for row in range(self._source.rowCount()):
            item = self._source.item(row)
            fam = item.data(_FONT_FAMILY_ROLE)
            item.setData(bool(fam and fam.lower() in fav), _FONT_FAV_ROLE)

    def _on_star_clicked(self, proxy_index):
        family = proxy_index.data(_FONT_FAMILY_ROLE)
        if not family:
            return
        low = family.lower()
        fav = self._owner._fav_fonts
        now = low not in {f.lower() for f in fav}
        fav[:] = [f for f in fav if f.lower() != low]
        if now:
            fav.append(family)
            fav.sort(key=str.lower)
        src = self._proxy.mapToSource(proxy_index)
        self._source.item(src.row()).setData(now, _FONT_FAV_ROLE)
        self._owner._save_font_prefs()
        self._owner._update_fav_button()
        if self._filter == ("favorites",):
            self._proxy.invalidateFilter()
        self._update_footer()
        self.favoriteToggled.emit(family, now)

    # ---- picking a font -----------------------------------------------------
    def _on_row_picked(self, proxy_index):
        family = proxy_index.data(_FONT_FAMILY_ROLE)
        if family:
            self.set_current_family(family)
            self.fontSelected.emit(family)
            self.close_panel()

    # ---- right-click: collections ------------------------------------------
    def _on_row_context(self, proxy_index, global_pos):
        family = proxy_index.data(_FONT_FAMILY_ROLE)
        if not family:
            return
        menu = QMenu(self._panel)
        is_fav = family in self._owner._fav_fonts
        fav_act = menu.addAction("Remove from favorites" if is_fav else "Add to favorites")
        fav_act.triggered.connect(
            lambda _=False, i=QModelIndex(proxy_index): self._on_star_clicked(i)
        )
        menu.addSeparator()
        cols = self._owner._font_collections
        add_menu = menu.addMenu("Add to collection")
        for name in cols:
            if family not in cols[name]:
                add_menu.addAction(name).triggered.connect(
                    lambda _=False, n=name, f=family: self._add_to_collection(f, n)
                )
        if not add_menu.actions():
            empty = add_menu.addAction("(in all collections)")
            empty.setEnabled(False)
        add_menu.addSeparator()
        add_menu.addAction("New collection…").triggered.connect(
            lambda _=False, f=family: self._new_collection(f)
        )
        in_cols = [n for n in cols if family in cols[n]]
        if in_cols:
            rem_menu = menu.addMenu("Remove from collection")
            for name in in_cols:
                rem_menu.addAction(name).triggered.connect(
                    lambda _=False, n=name, f=family: self._remove_from_collection(f, n)
                )
        menu.exec(global_pos)

    # ---- collections CRUD ---------------------------------------------------
    def _rebuild_collections(self):
        accent = THEMES[self._owner._current_theme]["accent"]
        self._collection_tiles = []
        grid = self._collections_grid
        while grid.count():
            w = grid.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        while self._mono_slot.count():
            w = self._mono_slot.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

        # Personal collections + a matching New-collection tile, 2-column grid.
        folder = self._icon_collection(accent)
        cells = []
        for name, fonts in self._owner._font_collections.items():
            tile = _CollectionTile(name, len(fonts), folder, max_name_w=118)
            tile._filter = ("collection", name)
            tile.set_selected(self._filter == tile._filter)
            tile.clicked.connect(lambda n=name: self._set_filter(("collection", n)))
            tile.context.connect(lambda pos, n=name: self._collection_row_menu(n, pos))
            cells.append(tile)
            self._collection_tiles.append(tile)
        new_tile = _CollectionTile("New collection", 0, self._icon_folder_plus(accent),
                                   show_count=False, max_name_w=150)
        new_tile.setObjectName("fontTileNew")
        new_tile.clicked.connect(lambda: self._new_collection())
        cells.append(new_tile)
        for i, tile in enumerate(cells):
            grid.addWidget(tile, i // 2, i % 2)
        grid_rows = max(1, (len(cells) + 1) // 2)
        self._coll_scroll.setFixedHeight(min(grid_rows * 40 + (grid_rows - 1) * 6, 130))

        # Monospace — a built-in filter, fixed below the grid, with a chevron.
        mono = _CollectionTile("Monospace", 0, self._icon_code(accent),
                               show_count=False, chevron=True)
        mono._filter = ("mono",)
        mono.set_selected(self._filter == ("mono",))
        mono.clicked.connect(lambda: self._set_filter(("mono",)))
        self._mono_slot.addWidget(mono)
        self._collection_tiles.append(mono)

    def _collection_row_menu(self, name, global_pos):
        menu = QMenu(self._panel)
        menu.addAction("Rename…").triggered.connect(
            lambda _=False, n=name: self._rename_collection(n)
        )
        menu.addAction("Delete").triggered.connect(
            lambda _=False, n=name: self._delete_collection(n)
        )
        menu.exec(global_pos)

    def _new_collection(self, add_font=None):
        name = self._ask_name("New collection", "Collection name:", "")
        if not name:
            return
        if name in self._owner._font_collections:
            QMessageBox.information(self._panel, "Collections",
                                    f"A collection named “{name}” already exists.")
            return
        self._owner._font_collections[name] = [add_font] if add_font else []
        self._owner._save_font_prefs()
        self._rebuild_collections()

    def _rename_collection(self, old):
        name = self._ask_name("Rename collection", "New name:", old)
        if not name or name == old:
            return
        if name in self._owner._font_collections:
            QMessageBox.information(self._panel, "Collections",
                                    f"A collection named “{name}” already exists.")
            return
        cols = self._owner._font_collections
        # Preserve order while renaming the key.
        self._owner._font_collections = {
            (name if k == old else k): v for k, v in cols.items()
        }
        if self._filter == ("collection", old):
            self._filter = ("collection", name)
        self._owner._save_font_prefs()
        self._rebuild_collections()
        self._apply_filter()

    def _delete_collection(self, name):
        if QMessageBox.question(
            self._panel, "Delete collection",
            f"Delete the collection “{name}”?\n"
            "(Your fonts stay installed — only the collection is removed.)",
        ) != QMessageBox.StandardButton.Yes:
            return
        self._owner._font_collections.pop(name, None)
        if self._filter == ("collection", name):
            self._filter = ("all",)
            self._chip_all.setChecked(True)
        self._owner._save_font_prefs()
        self._rebuild_collections()
        self._apply_filter()

    def _add_to_collection(self, family, name):
        fonts = self._owner._font_collections.setdefault(name, [])
        if family not in fonts:
            fonts.append(family)
            self._owner._save_font_prefs()
            self._rebuild_collections()
            if self._filter == ("collection", name):
                self._proxy.invalidateFilter()

    def _remove_from_collection(self, family, name):
        fonts = self._owner._font_collections.get(name, [])
        if family in fonts:
            fonts.remove(family)
            self._owner._save_font_prefs()
            self._rebuild_collections()
            if self._filter == ("collection", name):
                self._proxy.invalidateFilter()
                self._update_footer()

    def _ask_name(self, title, label, initial):
        dialog = QInputDialog(self._panel)
        dialog.setWindowTitle(title)
        dialog.setLabelText(label)
        dialog.setTextValue(initial)
        t = THEMES[self._owner._current_theme]
        dialog.setStyleSheet(
            f"QInputDialog, QDialog {{ background: {t['chrome_bottom']}; }}"
            f"QLabel {{ color: {t['chrome_fg']}; background: transparent; }}"
            f"QLineEdit {{ background: {t['surface']}; color: {t['chrome_fg']};"
            f" border: 1px solid {t['border']}; border-radius: 6px; padding: 5px; }}"
            f"QPushButton {{ background: {t['surface']}; color: {t['chrome_fg']};"
            f" border: 1px solid {t['border']}; border-radius: 6px; padding: 5px 16px; }}"
            f"QPushButton:hover {{ background: {t['button_hover']}; }}"
        )
        if dialog.exec():
            return dialog.textValue().strip()
        return ""

    # ---- add fonts ----------------------------------------------------------
    def _add_fonts(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self._panel, "Add fonts to MoonScribe", "",
            "Fonts (*.ttf *.otf *.ttc)",
        )
        if not paths:
            return
        dest = _custom_fonts_dir()
        added = 0
        for src in paths:
            try:
                target = os.path.join(dest, os.path.basename(src))
                if os.path.abspath(src) != os.path.abspath(target):
                    shutil.copy2(src, target)
                if QFontDatabase.addApplicationFont(target) != -1:
                    added += 1
            except OSError:
                continue
        if added:
            self.refresh_families()
            self._rebuild_source_model()
            self._refresh_stars()
            self._apply_filter()
            self._update_footer()
        QMessageBox.information(
            self._panel, "Add fonts",
            f"Added {added} font file(s). They'll be here next time too." if added
            else "No new fonts were added.",
        )

    # ---- theming the panel --------------------------------------------------
    @staticmethod
    def _blend(c1, c2, frac):
        """Mix c1 toward c2 by frac (0..1) — used to lift tiles off the panel."""
        a, b = QColor(c1), QColor(c2)
        return QColor(
            round(a.red() + (b.red() - a.red()) * frac),
            round(a.green() + (b.green() - a.green()) * frac),
            round(a.blue() + (b.blue() - a.blue()) * frac),
        ).name()

    def _apply_panel_theme(self):
        t = THEMES[self._owner._current_theme]
        self._list.itemDelegate().set_theme(
            t["chrome_fg"], t["sel_bg"], t["sel_fg"], t["button_hover"], t["surface"])
        self._search_action.setIcon(self._icon_search(t["muted"]))
        chip_on = t["accent"]
        tile_bg = t["surface"]  # consistent with the font-row background
        tile_hover = self._blend(t["surface"], t["chrome_fg"], 0.10)
        self._panel.setStyleSheet(f"""
            #fontPanel {{ background: {t['chrome_bottom']};
                border: 1px solid {t['border']}; border-radius: 14px; }}
            #fontPanelTitle {{ color: {t['chrome_fg']}; font-size: 16px; font-weight: bold; }}
            #fontPanelClose {{ color: {t['muted']}; border: none; font-size: 16px; }}
            #fontPanelClose:hover {{ color: {t['chrome_fg']}; }}
            QLineEdit#fontSearch {{ background: {t['surface']}; color: {t['chrome_fg']};
                border: 1px solid {t['border']}; border-radius: 10px; padding: 9px 12px; }}
            QToolButton#fontChip {{ background: {t['surface']}; color: {t['chrome_fg']};
                border: 1px solid {t['border']}; border-radius: 8px; padding: 4px 8px;
                font-size: 12px; }}
            QToolButton#fontChip:checked {{ background: {chip_on}; color: #ffffff;
                border: 1px solid {chip_on}; }}
            QLabel#fontSideHead, QLabel#fontListTitle {{ color: {t['muted']};
                font-size: 11px; font-weight: bold; letter-spacing: 1px; }}
            QToolButton#fontListSort {{ color: {t['muted']}; font-size: 11px;
                border: none; background: transparent; }}
            QToolButton#fontListSort:hover {{ color: {t['chrome_fg']}; }}
            QToolButton#fontSideAdd {{ color: {t['muted']}; border: none; font-size: 14px; }}
            QToolButton#fontSideAdd:hover {{ color: {t['chrome_fg']}; }}
            QFrame#fontTile {{ background: {tile_bg}; border: none; border-radius: 8px; }}
            QFrame#fontTile:hover {{ background: {tile_hover}; }}
            QFrame#fontTile[selected="true"] {{ background: {t['button_hover']}; }}
            QLabel#fontTileName {{ color: {t['chrome_fg']}; background: transparent; }}
            QLabel#fontTileCount {{ color: {t['muted']}; background: transparent; }}
            QLabel#fontTileChevron {{ color: {t['muted']}; background: transparent;
                font-size: 15px; }}
            QFrame#fontTileNew {{ background: {tile_bg}; border: none; border-radius: 8px; }}
            QFrame#fontTileNew:hover {{ background: {tile_hover}; }}
            QFrame#fontTileNew QLabel#fontTileName {{ color: {t['accent']}; }}
            QFrame#fontTileDivider {{ color: {t['border']}; max-height: 1px; }}
            QScrollArea#fontCollScroll {{ background: transparent; border: none; }}
            QScrollArea#fontCollScroll > QWidget {{ background: transparent; }}
            QWidget#fontCollGrid {{ background: transparent; }}
            QListView {{ background: transparent; border: none; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 1px; }}
            QScrollBar::handle:vertical {{ background: {t['scrollbar']};
                border-radius: 4px; min-height: 30px; }}
            QScrollBar::handle:vertical:hover {{ background: {t['scrollbar_hover']}; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
            QToolButton#fontAddBtn {{ background: {t['surface']}; color: {t['chrome_fg']};
                border: 1px solid {t['border']}; border-radius: 10px; padding: 9px 16px; }}
            QToolButton#fontAddBtn:hover {{ background: {t['button_hover']}; }}
            QLabel#fontFooterCount {{ color: {t['muted']}; }}
        """)

    # ---- events -------------------------------------------------------------
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.close_panel()
                return True
            # Down from the search box drops into the list for arrow navigation.
            if obj is self._search_box and event.key() == Qt.Key.Key_Down:
                if self._proxy.rowCount():
                    self._list.setFocus()
                    if not self._list.currentIndex().isValid():
                        self._list.setCurrentIndex(self._proxy.index(0, 0))
                return True
        return super().eventFilter(obj, event)


class SpellHighlighter(QSyntaxHighlighter):
    """Underlines misspelled words with a red wavy line as an overlay layer.

    The formatting is a highlight layer, not document content, so it never ends
    up in saved HTML.  The owning MoonScribe supplies the checker and on/off
    state, letting a menu toggle simply rehighlight to show or clear the marks.
    """

    _WORD_RE = re.compile(r"[A-Za-z][A-Za-z']*")

    def __init__(self, document, owner):
        super().__init__(document)
        self._owner = owner

    def highlightBlock(self, text):
        checker = self._owner._spell
        if checker is None or not self._owner._spell_enabled:
            return
        fmt = QTextCharFormat()
        fmt.setUnderlineColor(QColor("#e0564f"))
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        for match in self._WORD_RE.finditer(text):
            word = match.group()
            if len(word) < 2:
                continue
            if word.lower() not in checker:
                self.setFormat(match.start(), len(word), fmt)


class MoonScribe(QMainWindow):
    def __init__(self):
        super().__init__()
        # Roomy default; the writing area gets the extra space. The window can
        # still be dragged down to a 700px minimum before it stops narrowing.
        # Clamp to the screen so it never opens larger than a small display.
        screen = QApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        default_w = min(1010, avail.width()) if avail else 1010
        default_h = min(880, avail.height()) if avail else 880
        self.resize(default_w, default_h)
        self.setMinimumWidth(min(700, default_w))

        # Session-only tabs: several notes can be open at once, but they're
        # never restored across launches — every start begins with one blank
        # tab.  Each tab is its own QTextEdit carrying its own path/state; the
        # `editor` property below always points at the current tab, so the rest
        # of the app keeps talking to "the editor" exactly as before.
        self._wrap_mode = QTextEdit.LineWrapMode.WidgetWidth  # word wrap on
        self._highlighters = []  # one spell highlighter per open editor
        # The notebook file this session is working in, so "Save Notebook" can
        # write straight back to it without re-asking for the name every time.
        self._notebook_path = None

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(False)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        # The native tab bar can only scroll sideways, never wrap.  Hide it and
        # drive the QTabWidget's pages with our own wrapping tab strip, so many
        # tabs stack onto rows instead of running off the edge.  Reordering,
        # renaming and the × close buttons all live on the custom chips.
        self.tabs.tabBar().hide()
        self._tab_chips = []
        self._tab_drag_source = None
        self._tab_strip = _TabStrip(self)

        # A slim "update available" notice lives just above the editor, tucked
        # under the toolbars.  It stays hidden unless the launch-time check finds
        # a newer release, so the calm layout is untouched the rest of the time.
        self._update_bar = self._make_update_bar()
        central = QWidget()
        central_layout = QVBoxLayout(central)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)
        central_layout.addWidget(self._update_bar)
        central_layout.addWidget(self._tab_strip)
        central_layout.addWidget(self.tabs)
        self.setCentralWidget(central)

        # Persisted font preferences (favorites + recently used).
        self.RECENT_MAX = 10
        self._settings = QSettings("MoonScribe", "MoonScribe")
        self._fav_fonts = list(self._settings.value("fonts/favorites", []) or [])
        self._recent_fonts = list(self._settings.value("fonts/recent", []) or [])
        self._last_font = self._settings.value("fonts/last", "") or ""
        # Personal font Collections: {name: [family, ...]}; a font may be in many.
        # Stored as JSON so the ordered, nested structure round-trips cleanly.
        raw_collections = self._settings.value("fonts/collections", "") or ""
        try:
            loaded = json.loads(raw_collections) if raw_collections else {}
            self._font_collections = loaded if isinstance(loaded, dict) else {}
        except (ValueError, TypeError):
            self._font_collections = {}
        self._load_custom_fonts()  # register user-added fonts before the chooser
        # Last colours chosen this session, for one-click re-apply (None = none yet).
        self._last_text_color = None
        self._last_highlight_color = None
        # Recently used colours (hex), shared across every picker, kept across launches.
        self._recent_colors = list(self._settings.value("colors/recent", []) or [])

        # The document's base font: what blank lines and un-formatted text fall
        # back to.  Kept in step with toolbar picks (when nothing is selected)
        # and pushed onto the document as its default, so clicking into an
        # unwritten line never snaps the toolbar — or the next keystrokes — back
        # to the tiny built-in default face.
        self._base_font = QFont()
        self._base_font.setPointSize(12)  # applied to each editor's document

        # Recently used emojis, shown as a cluster at the left of the emoji bar.
        self.EMOJI_RECENT_MAX = 8
        self._recent_emojis = list(self._settings.value("emojis/recent", []) or [])

        # Restore the last-used theme, falling back to the default if unknown.
        saved_theme = self._settings.value("theme", DEFAULT_THEME)
        self._current_theme = saved_theme if saved_theme in THEMES else DEFAULT_THEME
        self._canvas_size = None  # last size the cosmic scene was painted at
        self._cosmic_art = QPixmap(COSMIC_ART)  # null if the file is missing
        # Cached painted window backdrop (gradient + starfield) for themes that
        # use one; regenerated when the window size or theme changes.
        self._bg_pixmap = None
        self._bg_size = None

        # Spellchecker: a red wavy underline overlay plus right-click suggestions.
        self._spell = SpellChecker() if SpellChecker is not None else None
        self._spell_enabled = self._spell is not None
        # Words the user has taught MoonScribe (e.g. World of Warcraft names),
        # remembered across launches and folded into the checker so they stop
        # being flagged.  Stored lower-case to match how the checker compares.
        self._custom_words = set(self._settings.value("spell/custom_words", []) or [])
        if self._spell is not None and self._custom_words:
            self._spell.word_frequency.load_words(self._custom_words)
        # Each tab's editor gets its own highlighter + context menu in _new_editor.

        # Autosave / crash recovery bookkeeping.
        appdata = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppDataLocation
        )
        self._recovery_path = os.path.join(appdata, "autosave.html")

        # Open the first blank tab now, so the rest of setup has a live editor.
        self._add_tab()

        self._build_menu()
        self._build_toolbar()
        self._build_emoji_bar()
        self._build_glyph_bar()
        self._build_status_bar()
        self._build_theme_menu()
        self._apply_theme(self._current_theme)
        # Crescent-moon artwork for the title bar / taskbar (falls back to the
        # painted crescent if the image is missing).
        icon = QIcon(ICON_PNG)
        self.setWindowIcon(icon if not icon.isNull() else self._moon_icon("#c9b9f5"))
        self._update_title()
        # (Per-editor signals — modification, format sync, counts, spellcheck —
        #  are wired up in _new_editor when each tab is created.)
        # Start typing in the last font used, so it carries across sessions.
        self._restore_last_font()

        # Autosave a recovery copy every 60 seconds while there are edits.
        self._autosave_timer = QTimer(self)
        self._autosave_timer.setInterval(60_000)
        self._autosave_timer.timeout.connect(self._autosave)
        self._autosave_timer.start()
        # Offer to restore a leftover recovery file once the window is up.
        QTimer.singleShot(0, self._maybe_recover)
        # A moment later, quietly check GitHub for a newer release.  Fully silent
        # if offline or if we're already current — it never blocks or nags.
        QTimer.singleShot(1500, self._check_for_update)

    # ---- Tabs (session-only) ----------------------------------------------
    # The whole app is written against `self.editor`; making it a property that
    # returns the current tab's QTextEdit means every existing feature keeps
    # working while operating on whichever note is in front.  Per-note bits
    # (file path, import name) live on the editor object itself.
    @property
    def editor(self):
        return self.tabs.currentWidget()

    @property
    def current_path(self):
        e = self.editor
        return e._path if e is not None else None

    @current_path.setter
    def current_path(self, value):
        e = self.editor
        if e is not None:
            e._path = value

    @property
    def _suggested_name(self):
        e = self.editor
        return e._suggested if e is not None else None

    @_suggested_name.setter
    def _suggested_name(self, value):
        e = self.editor
        if e is not None:
            e._suggested = value

    def _all_editors(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def _new_editor(self):
        """Build a fully wired editor for a new tab (same setup the single
        editor used to get, plus its own path/state and spell highlighter)."""
        editor = FormatKeepingTextEdit()
        editor.setFrameShape(QFrame.Shape.NoFrame)
        editor.setLineWrapMode(self._wrap_mode)
        editor.setPlaceholderText("Begin writing…")
        editor.document().setDocumentMargin(36)
        editor.document().setDefaultFont(self._base_font)

        # Per-note state (mirrors the old self.current_path / _suggested_name).
        editor._path = None
        editor._suggested = None

        # Right-click spelling suggestions for this note.
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        editor.customContextMenuRequested.connect(
            lambda pos, e=editor: self._editor_context_menu(e, pos)
        )
        editor._highlighter = SpellHighlighter(editor.document(), self)
        self._highlighters.append(editor._highlighter)

        # Repaint the cosmic scene whenever this note's writing area resizes.
        editor.viewport().installEventFilter(self)
        editor.document().modificationChanged.connect(
            lambda _=False, e=editor: self._on_modified_changed(e)
        )
        editor.currentCharFormatChanged.connect(self._sync_toolbar)
        editor.textChanged.connect(self._update_counts)

        # A brand-new note is pristine: setting the default font and attaching
        # the spell highlighter can dirty the document, so clear that here.
        # Otherwise every empty tab would falsely prompt "unsaved changes".
        editor.document().setModified(False)
        return editor

    def _add_tab(self, make_current=True):
        """Create a fresh blank tab and (by default) switch to it."""
        editor = self._new_editor()
        index = self.tabs.addTab(editor, "Untitled")
        self._apply_editor_appearance_one(editor, THEMES[self._current_theme])
        if make_current:
            self.tabs.setCurrentIndex(index)
        self._update_tabbar_visibility()
        return editor

    def _close_icon(self, color):
        """A small, theme-coloured × drawn to match the tab text."""
        size = 16
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        m = 4.5
        painter.drawLine(QPointF(m, m), QPointF(size - m, size - m))
        painter.drawLine(QPointF(size - m, m), QPointF(m, size - m))
        painter.end()
        return QIcon(pixmap)

    def _update_tabbar_visibility(self):
        """Rebuild the custom tab strip (shown only with 2+ notes)."""
        self._rebuild_tabs()

    def _style_tab_chip(self, chip, selected, theme):
        # Keep tabs clearly visible on every theme: a solid chip with a real
        # border; the active tab pops with the accent colour and bold text.
        if selected:
            bg, fg, border, weight = (
                theme["button_hover"], theme["chrome_fg"], theme["accent"], "bold")
        else:
            bg, fg, border, weight = (
                theme["surface"], theme["chrome_fg"], theme["muted"], "normal")
        chip.setStyleSheet(
            f"#tabChip {{ background: {bg}; border: 1px solid {border};"
            " border-radius: 9px; }"
            f"#tabChip QLabel {{ color: {fg}; background: transparent;"
            f" font-weight: {weight}; }}"
            "#tabChip QToolButton { background: transparent; border: none; }"
        )

    def _rebuild_tabs(self):
        """Rebuild the wrapping tab strip from the (hidden) QTabWidget's tabs."""
        strip = self._tab_strip
        while strip.flow.count():
            item = strip.flow.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._tab_chips = []
        theme = THEMES[self._current_theme]
        close_icon = self._close_icon(theme["glyph_fg"])
        current = self.tabs.currentWidget()
        for i in range(self.tabs.count()):
            editor = self.tabs.widget(i)
            chip = _TabChip(self, editor)
            chip.set_text(self.tabs.tabText(i))
            chip.set_close_icon(close_icon)
            self._style_tab_chip(chip, editor is current, theme)
            strip.flow.addWidget(chip)
            self._tab_chips.append(chip)
        strip.setVisible(self.tabs.count() > 1)
        strip.updateGeometry()

    def _refresh_tab_selection(self):
        """Restyle chips so the current tab stands out, without a full rebuild."""
        theme = THEMES[self._current_theme]
        current = self.tabs.currentWidget()
        for chip in self._tab_chips:
            self._style_tab_chip(chip, chip.editor is current, theme)

    def _tab_chip_context(self, chip, global_pos):
        """Right-click a chip: rename or close that tab."""
        if self.tabs.indexOf(chip.editor) < 0:
            return
        menu = QMenu(self)
        menu.addAction("Rename tab…").triggered.connect(
            lambda _=False, e=chip.editor: self._rename_tab(self.tabs.indexOf(e))
        )
        menu.addSeparator()
        menu.addAction("Close tab").triggered.connect(
            lambda _=False, e=chip.editor: self._close_tab(self.tabs.indexOf(e))
        )
        menu.exec(global_pos)

    def _reorder_tab(self, src_editor, target_editor, after):
        """Move a dragged tab next to a target chip (or to the end if None)."""
        src = self.tabs.indexOf(src_editor)
        if src < 0:
            self._tab_drag_source = None
            return
        if target_editor is None:
            to = self.tabs.count() - 1
        else:
            dst = self.tabs.indexOf(target_editor)
            if dst < 0:
                self._tab_drag_source = None
                return
            if src < dst:
                to = dst if after else dst - 1
            else:
                to = dst + 1 if after else dst
        to = max(0, min(self.tabs.count() - 1, to))
        if to != src:
            self.tabs.tabBar().moveTab(src, to)
        self._tab_drag_source = None
        self._rebuild_tabs()

    def _update_tab_label(self, editor):
        index = self.tabs.indexOf(editor)
        if index < 0:
            return
        if editor._path:
            name = os.path.basename(editor._path)
        elif editor._suggested:
            name = editor._suggested
        else:
            name = "Untitled"
        marker = "*" if editor.document().isModified() else ""
        self.tabs.setTabText(index, f"{marker}{name}")
        for chip in self._tab_chips:  # keep the custom strip's label in step
            if chip.editor is editor:
                chip.set_text(f"{marker}{name}")
                break

    def _on_tab_changed(self, index):
        editor = self.editor
        if editor is None:
            return
        self._refresh_tab_selection()
        self._update_counts()
        self._update_title()
        self._sync_toolbar(editor.currentCharFormat())
        if THEMES[self._current_theme]["cosmic"]:
            editor._canvas_size = None
            self._refresh_cosmic_canvas(editor, force=True)
        elif THEMES[self._current_theme].get("starfield"):
            editor._canvas_size = None
            self._refresh_editor_starfield(editor, force=True)
        editor.setFocus()

    def _on_modified_changed(self, editor):
        self._update_tab_label(editor)
        if editor is self.editor:
            self._update_title()

    def _target_editor_for_open(self):
        """Open into the current tab if it's pristine (blank + unsaved),
        otherwise open the file in a new tab."""
        e = self.editor
        if (
            e is not None
            and e._path is None
            and not e.document().isModified()
            and not e.toPlainText().strip()
        ):
            return e
        return self._add_tab()

    def _close_current_tab(self):
        self._close_tab(self.tabs.currentIndex())

    def _close_tab(self, index):
        editor = self.tabs.widget(index)
        if editor is None:
            return
        if not self._confirm_close_editor(editor):
            return
        if editor._highlighter in self._highlighters:
            self._highlighters.remove(editor._highlighter)
        self.tabs.removeTab(index)
        editor.deleteLater()
        # Never leave zero tabs — closing the last note opens a fresh blank one.
        if self.tabs.count() == 0:
            self._add_tab()
        self._update_tabbar_visibility()

    def _rename_tab(self, index):
        """Rename a tab.  For an unsaved note this sets a friendly label that
        travels into notebooks.  For a note already saved to its own file, the
        tab shows the filename, so renaming renames the file on disk (same
        folder and extension) — keeping the label and the file in step."""
        editor = self.tabs.widget(index)
        if editor is None:
            return
        saved = bool(editor._path)
        if editor._suggested:
            current = editor._suggested
        elif editor._path:
            current = os.path.splitext(os.path.basename(editor._path))[0]
        else:
            current = ""

        theme = THEMES[self._current_theme]
        dialog = QInputDialog(self)
        dialog.setWindowTitle("Rename tab")
        dialog.setLabelText("New file name:" if saved else "Tab name:")
        dialog.setTextValue(current)
        dialog.setInputMode(QInputDialog.InputMode.TextInput)
        dialog.setStyleSheet(
            f"QInputDialog, QDialog {{ background: {theme['chrome_bottom']}; }}"
            f"QLabel {{ color: {theme['chrome_fg']}; background: transparent; }}"
            f"QLineEdit {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 5px; }}"
            f"QPushButton {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 5px 16px; }}"
            f"QPushButton:hover {{ background: {theme['button_hover']}; }}"
        )
        if not dialog.exec():
            return
        name = dialog.textValue().strip()
        if not name:
            return
        if saved:
            self._rename_saved_file(editor, name)
        else:
            editor._suggested = name
            self._update_tab_label(editor)
            if editor is self.editor:
                self._update_title()

    def _rename_saved_file(self, editor, name):
        """Rename a saved note's file on disk, keeping its folder + extension."""
        old = editor._path
        folder = os.path.dirname(old)
        ext = os.path.splitext(old)[1] or ".mnote"  # preserve the real extension
        base = name
        if ext and base.lower().endswith(ext.lower()):
            base = base[: -len(ext)]  # user re-typed the extension; don't double it
        base = base.strip()
        if not base:
            return

        invalid = '<>:"/\\|?*'
        if any(c in base for c in invalid):
            QMessageBox.warning(
                self, "Rename note",
                "A file name can't contain any of these characters:\n"
                "        < > : \" / \\ | ? *",
            )
            return

        new = os.path.join(folder, base + ext)
        if os.path.normcase(os.path.abspath(new)) == os.path.normcase(os.path.abspath(old)):
            return  # same name — nothing to do
        if os.path.exists(new):
            QMessageBox.warning(
                self, "Rename note",
                f"A file named “{base + ext}” already exists in this "
                "folder.\nPlease choose a different name.",
            )
            return
        try:
            os.rename(old, new)
        except OSError as exc:
            QMessageBox.warning(
                self, "Rename note",
                f"Sorry, the file couldn't be renamed:\n{exc}",
            )
            return
        editor._path = new
        editor._suggested = None  # the filename is the label again
        self._update_tab_label(editor)
        if editor is self.editor:
            self._update_title()

    def _confirm_close_editor(self, editor):
        """Return True if this note is safe to close (saved, discarded, or had
        no unsaved changes).  Warns for THIS note specifically."""
        if not editor.document().isModified():
            return True
        self.tabs.setCurrentWidget(editor)  # show what's being decided on
        choice = QMessageBox.warning(
            self,
            "MoonScribe",
            "This note has unsaved changes. Save them?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if choice == QMessageBox.StandardButton.Save:
            return self.file_save()
        if choice == QMessageBox.StandardButton.Discard:
            return True
        return False  # Cancel

    # ---- Menu construction -------------------------------------------------
    def _build_menu(self):
        file_menu = self.menuBar().addMenu("&File")
        self._add_action(file_menu, "&New Tab", QKeySequence.StandardKey.New, self.file_new)
        self._add_action(file_menu, "&Open…", QKeySequence.StandardKey.Open, self.file_open)
        self._add_action(file_menu, "&Close Tab", QKeySequence.StandardKey.Close, self._close_current_tab)
        file_menu.addSeparator()
        self._add_action(file_menu, "&Save", QKeySequence.StandardKey.Save, self.file_save)
        self._add_action(file_menu, "Save &As…", QKeySequence.StandardKey.SaveAs, self.file_save_as)

        export_menu = file_menu.addMenu("&Export")
        self._add_action(export_menu, "Offline &HTML…", None, self.export_html)
        self._add_action(export_menu, "&PDF…", None, self.export_pdf)
        self._add_action(export_menu, "Plain &Text…", None, self.export_txt)

        file_menu.addSeparator()
        self._add_action(file_menu, "Save Note&book", None, self.save_notebook)
        self._add_action(file_menu, "Save Notebook As…", None, self.save_notebook_as)
        self._add_action(file_menu, "Open Not&ebook…", None, self.open_notebook)

        file_menu.addSeparator()
        # Use an explicit Ctrl+Q rather than StandardKey.Quit: on Windows the
        # latter renders in the menu's shortcut column as the literal word
        # "Exit", so the row reads "Exit    Exit".
        self._add_action(file_menu, "E&xit", QKeySequence("Ctrl+Q"), self.close)

        edit_menu = self.menuBar().addMenu("&Edit")
        # These must act on the CURRENT tab, so route through the self.editor
        # property at trigger time — binding self.editor.undo directly here
        # would freeze them to whichever tab happened to be open at startup.
        self._add_action(edit_menu, "&Undo", QKeySequence.StandardKey.Undo, lambda: self.editor.undo())
        self._add_action(edit_menu, "&Redo", QKeySequence.StandardKey.Redo, lambda: self.editor.redo())
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Cu&t", QKeySequence.StandardKey.Cut, lambda: self.editor.cut())
        self._add_action(edit_menu, "&Copy", QKeySequence.StandardKey.Copy, lambda: self.editor.copy())
        self._add_action(edit_menu, "&Paste", QKeySequence.StandardKey.Paste, lambda: self.editor.paste())
        edit_menu.addSeparator()
        self._add_action(edit_menu, "Select &All", QKeySequence.StandardKey.SelectAll, lambda: self.editor.selectAll())
        edit_menu.addSeparator()
        wrap_action = QAction("&Word Wrap", self, checkable=True)
        wrap_action.setChecked(True)
        wrap_action.toggled.connect(self._toggle_word_wrap)
        edit_menu.addAction(wrap_action)

        self.spell_action = QAction("Check &Spelling", self, checkable=True)
        self.spell_action.setChecked(self._spell_enabled)
        self.spell_action.setEnabled(self._spell is not None)
        self.spell_action.toggled.connect(self._toggle_spellcheck)
        edit_menu.addAction(self.spell_action)

        # Format menu is populated later (glyph toggle + theme submenu); create it
        # here so the menu order stays File / Edit / Format / Help.
        self.format_menu = self.menuBar().addMenu("F&ormat")
        columns_menu = self.format_menu.addMenu("&Columns")
        for count in (2, 3, 4, 5):
            columns_menu.addAction(f"Insert {count} columns").triggered.connect(
                lambda _=False, n=count: self._insert_columns(n)
            )
        columns_menu.addSeparator()
        columns_menu.addAction("Column color…").triggered.connect(
            lambda _=False: self._set_column_color()
        )
        columns_menu.addAction("Remove columns").triggered.connect(
            lambda _=False: self._remove_columns()
        )
        self._add_action(self.format_menu, "Insert &Image…", None, self._insert_image)
        self._add_action(self.format_menu, "&Resize Image…", None, self._resize_image)

        help_menu = self.menuBar().addMenu("&Help")
        self._add_action(help_menu, "&About MoonScribe", None, self._show_about)

    def _add_action(self, menu, text, shortcut, handler):
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(shortcut)
        action.triggered.connect(handler)
        menu.addAction(action)
        return action

    def _toggle_word_wrap(self, on):
        self._wrap_mode = (
            QTextEdit.LineWrapMode.WidgetWidth if on else QTextEdit.LineWrapMode.NoWrap
        )
        for editor in self._all_editors():
            editor.setLineWrapMode(self._wrap_mode)

    # ---- Spellchecker ------------------------------------------------------
    def _toggle_spellcheck(self, on):
        self._spell_enabled = on
        for highlighter in self._highlighters:  # apply or clear across all tabs
            highlighter.rehighlight()

    def _editor_context_menu(self, editor, pos):
        """Standard editor menu, prefixed with spelling suggestions when the
        word under the cursor is misspelled."""
        menu = editor.createStandardContextMenu()
        # Right-clicking an image: offer resize + remove at the top.
        image_probe = self._image_cursor_at(pos)
        if image_probe is not None:
            first = menu.actions()[0] if menu.actions() else None
            resize_act = QAction("Resize image…", menu)
            resize_act.triggered.connect(
                lambda _=False, p=QTextCursor(image_probe): self._resize_image(p)
            )
            remove_act = QAction("Remove image", menu)
            remove_act.triggered.connect(
                lambda _=False, p=QTextCursor(image_probe): self._remove_image(p)
            )
            menu.insertActions(first, [resize_act, remove_act])
            menu.insertSeparator(first)
        # Right-clicking inside a columns block: offer to colour its dividers.
        if editor.cursorForPosition(pos).currentTable() is not None:
            first = menu.actions()[0] if menu.actions() else None
            col_act = QAction("Column color…", menu)
            col_act.triggered.connect(lambda _=False: self._set_column_color())
            menu.insertAction(first, col_act)
            menu.insertSeparator(first)
        if self._spell is not None and self._spell_enabled:
            first = menu.actions()[0] if menu.actions() else None
            spell_actions = []

            # The word actually right-clicked: offer close suggestions, and a
            # one-word "add to dictionary" when there's no selection to add in bulk.
            sel = editor.textCursor()
            has_sel = sel.hasSelection()
            cursor = editor.cursorForPosition(pos)
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            word = cursor.selectedText()
            word_flagged = bool(
                word
                and SpellHighlighter._WORD_RE.fullmatch(word)
                and word.lower() not in self._spell
            )
            if word_flagged:
                suggestions = self._spell.candidates(word.lower()) or set()
                # Drop the word itself; keep a handful of the closest matches.
                picks = [s for s in suggestions if s != word.lower()][:5]
                if picks:
                    for suggestion in picks:
                        act = QAction(suggestion, menu)
                        act.triggered.connect(
                            lambda _=False, w=suggestion, c=QTextCursor(cursor): self._replace_word(c, w)
                        )
                        spell_actions.append(act)
                else:
                    empty = QAction("(no suggestions)", menu)
                    empty.setEnabled(False)
                    spell_actions.append(empty)

            # Add-to-dictionary.  With a selection, add every flagged word in it
            # at once (great for a whole note after Ctrl+A); otherwise add just
            # the single word under the cursor.
            flagged_sel = self._flagged_words_in(sel.selectedText()) if has_sel else []
            if flagged_sel:
                n = len(flagged_sel)
                label = (
                    f"Add “{flagged_sel[0]}” to dictionary" if n == 1
                    else f"Add {n} flagged words to dictionary"
                )
                bulk = QAction(label, menu)
                bulk.triggered.connect(
                    lambda _=False, ws=list(flagged_sel): self._add_words_to_dictionary(ws)
                )
                spell_actions.append(bulk)
            elif word_flagged:
                add_one = QAction(f"Add “{word}” to dictionary", menu)
                add_one.triggered.connect(
                    lambda _=False, w=word: self._add_words_to_dictionary([w])
                )
                spell_actions.append(add_one)

            if spell_actions:
                menu.insertActions(first, spell_actions)
                menu.insertSeparator(first)
        menu.exec(self.editor.viewport().mapToGlobal(pos))

    def _replace_word(self, cursor, replacement):
        if cursor.selectedText()[:1].isupper():
            replacement = replacement[:1].upper() + replacement[1:]
        cursor.insertText(replacement)

    def _flagged_words_in(self, text):
        """Unique flagged (unknown) words in `text`, in first-seen order.

        Keeps each word's original casing for display; de-dupes case-insensitively.
        """
        if self._spell is None:
            return []
        seen = set()
        out = []
        for match in SpellHighlighter._WORD_RE.finditer(text):
            word = match.group()
            if len(word) < 2:
                continue
            low = word.lower()
            if low in seen or low in self._spell:
                continue
            seen.add(low)
            out.append(word)
        return out

    def _add_words_to_dictionary(self, words):
        """Teach the checker these words and remember them across launches."""
        if self._spell is None:
            return
        added = False
        for word in words:
            low = word.lower()
            if low and low not in self._custom_words:
                self._custom_words.add(low)
                self._spell.word_frequency.add(low)
                added = True
        if added:
            self._settings.setValue("spell/custom_words", sorted(self._custom_words))
            for highlighter in self._highlighters:  # clear the red underlines
                highlighter.rehighlight()

    def _show_about(self):
        """A friendly, theme-matched Help box — the MoonScribe-specific tips a
        new user might not spot (plus the 'created by' credit in Allura)."""
        theme = THEMES[self._current_theme]
        title = theme["chrome_fg"]
        head = theme["glyph_fg"]       # section headers stand out per theme
        body = theme["chrome_fg"]
        muted = theme["muted"]

        def section(header, text):
            return (
                f"<p style=\"font-family:'{LOGO_FONT_FAMILY}'; color:{head}; "
                f"font-size:21px;\">{header}</p>"
                f"<p style=\"color:{body};\">{text}</p>"
            )

        html = (
            "<div style=\"font-family:'Segoe UI';\">"
            f"<div align='center' style=\"font-family:'{LOGO_FONT_FAMILY}'; "
            f"font-size:34px; color:{title};\">☾ MoonScribe Help</div>"
            "<br>"
            + section(
                "🗂️ Tabs &amp; Notebooks",
                "Keep several notes open as tabs. To save a whole set for later, "
                "bundle them into one file with <b>File → Save Notebook</b> and "
                "reopen them together anytime.",
            )
            + section(
                "↔️ Columns",
                "<b>Format → Columns</b> splits part of a note into 2–5 "
                "side-by-side columns — lovely for organizing.",
            )
            + section(
                "🖼️ Images",
                "Paste (<b>Ctrl+V</b>) or drag a picture straight in, then "
                "<b>right-click</b> it to resize with a slider. It's tucked "
                "inside the note, so it travels with the file.",
            )
            + section(
                "🔔 Updates &amp; safety",
                "MoonScribe quietly lets you know when a new version is ready, "
                "and autosaves a backup every 60 seconds while you have unsaved "
                "changes.",
            )
            + "<br>"
            f"<div align='center' style=\"color:{muted}; font-size:12px;\">Version {APP_VERSION}</div>"
            f"<p align='center' style=\"font-family:'{LOGO_FONT_FAMILY}'; "
            "font-size:26px; color:#c39ae2;\">created by MermaidCat</p>"
            "</div>"
        )

        dialog = QDialog(self)
        dialog.setWindowTitle("About MoonScribe")
        dialog.resize(520, 540)
        dialog.setStyleSheet(
            f"QDialog {{ background: {theme['chrome_bottom']}; }}"
            "QScrollArea { background: transparent; border: none; }"
            "QLabel { background: transparent; }"
            f"QPushButton {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 6px 18px; }}"
            f"QPushButton:hover {{ background: {theme['button_hover']}; }}"
            f"QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; border-radius: 4px; }}"
            f"QScrollBar::handle:vertical {{ background: {theme['scrollbar']}; border-radius: 4px; min-height: 30px; }}"
        )
        outer = QVBoxLayout(dialog)
        content = QLabel()
        content.setTextFormat(Qt.TextFormat.RichText)
        content.setWordWrap(True)
        content.setText(html)
        content.setContentsMargins(8, 4, 8, 4)
        content.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll = QScrollArea()
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll, 1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(dialog.accept)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(close_btn)
        button_row.addStretch(1)
        outer.addLayout(button_row)
        dialog.exec()

    # ---- Toolbar -----------------------------------------------------------
    def _tool_button(self, tooltip, handler, text=None, font=None, checkable=False, objname=None):
        button = QToolButton()
        if text is not None:
            button.setText(text)
        if font is not None:
            button.setFont(font)
        if objname is not None:
            button.setObjectName(objname)
        button.setToolTip(tooltip)
        button.setCheckable(checkable)
        button.setAutoRaise(True)
        button.setFixedSize(34, 34)
        button.setIconSize(QSize(18, 18))
        button.clicked.connect(handler)
        return button

    def _build_toolbar(self):
        toolbar = QToolBar("Formatting")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        self._format_toolbar = toolbar  # used to size the window so it never overflows

        self.font_box = FontChooser(self)
        self.font_box.fontSelected.connect(self._on_font_selected)
        self.font_box.favoriteToggled.connect(self._on_font_favorite_toggled)
        toolbar.addWidget(self.font_box)

        self.fav_btn = self._tool_button("Add to favorites", self._toggle_favorite)
        toolbar.addWidget(self.fav_btn)

        self.size_box = QComboBox()
        self.size_box.setEditable(True)
        self.size_box.addItems(
            ["8", "9", "10", "11", "12", "14", "16", "18", "20", "24", "28", "36", "48", "72"]
        )
        self.size_box.setCurrentText("12")
        self.size_box.activated.connect(lambda _: self._apply_size(self.size_box.currentText()))
        self.size_box.lineEdit().returnPressed.connect(
            lambda: self._apply_size(self.size_box.currentText())
        )
        toolbar.addWidget(self.size_box)
        toolbar.addSeparator()

        # Character-style toggles.
        bold_font = QFont(); bold_font.setPointSize(12); bold_font.setBold(True)
        italic_font = QFont(); italic_font.setPointSize(12); italic_font.setItalic(True)
        underline_font = QFont(); underline_font.setPointSize(12); underline_font.setUnderline(True)
        strike_font = QFont(); strike_font.setPointSize(12); strike_font.setStrikeOut(True)

        self.bold_btn = self._tool_button("Bold", self._toggle_bold, text="B", font=bold_font, checkable=True)
        self.italic_btn = self._tool_button("Italic", self._toggle_italic, text="I", font=italic_font, checkable=True)
        self.underline_btn = self._tool_button("Underline", self._toggle_underline, text="U", font=underline_font, checkable=True)
        self.strike_btn = self._tool_button("Strikethrough", self._toggle_strike, text="S", font=strike_font, checkable=True)
        # Standard formatting shortcuts. Activating one clicks the checkable
        # button, so it toggles the format AND keeps the toolbar in sync.
        for btn, key in (
            (self.bold_btn, QKeySequence.StandardKey.Bold),
            (self.italic_btn, QKeySequence.StandardKey.Italic),
            (self.underline_btn, QKeySequence.StandardKey.Underline),
        ):
            btn.setShortcut(key)
            seq = btn.shortcut().toString()
            if seq:
                btn.setToolTip(f"{btn.toolTip()} ({seq})")
        for button in (self.bold_btn, self.italic_btn, self.underline_btn, self.strike_btn):
            toolbar.addWidget(button)
        toolbar.addSeparator()

        # Paragraph alignment + lists (icons painted per theme in _refresh_icons).
        self.align_left_btn = self._tool_button("Align left", lambda: self._align(Qt.AlignmentFlag.AlignLeft), checkable=True)
        self.align_center_btn = self._tool_button("Center", lambda: self._align(Qt.AlignmentFlag.AlignCenter), checkable=True)
        self.align_right_btn = self._tool_button("Align right", lambda: self._align(Qt.AlignmentFlag.AlignRight), checkable=True)
        self.list_btn = self._tool_button("Bullet list", self._toggle_bullets)
        for button in (self.align_left_btn, self.align_center_btn, self.align_right_btn, self.list_btn):
            toolbar.addWidget(button)
        toolbar.addSeparator()

        # Colour buttons: the main button re-applies your last colour instantly;
        # the little ▾ opens the picker to choose a new one. A swatch bar under
        # the glyph shows the colour that's currently loaded.
        self.text_color_btn = self._make_color_button(
            "A", "Text color", self._apply_text_color,
            self._set_text_color, self._choose_text_color,
        )
        self.highlight_btn = self._make_color_button(
            "\N{LOWER LEFT PENCIL}", "Highlight color", self._apply_highlight_color,
            self._set_highlight_color, self._choose_highlight_color,
            on_clear=self._clear_highlight, clear_label="No highlight",
        )
        toolbar.addWidget(self.text_color_btn)
        toolbar.addWidget(self.highlight_btn)

        # Push the theme picker + moon accent to the far right.
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)

        self.theme_combo = QComboBox()
        self.theme_combo.addItems(list(THEMES))
        self.theme_combo.setCurrentText(self._current_theme)
        self.theme_combo.setFixedWidth(140)
        self.theme_combo.textActivated.connect(self._apply_theme)
        toolbar.addWidget(self.theme_combo)

        self.moon_btn = QToolButton()
        self.moon_btn.setObjectName("moonButton")
        self.moon_btn.setToolTip("Cycle theme")
        self.moon_btn.setFixedSize(38, 38)
        self.moon_btn.setIconSize(QSize(22, 22))
        self.moon_btn.clicked.connect(self._cycle_theme)
        toolbar.addWidget(self.moon_btn)

        # Guard against feedback loops when we programmatically update controls.
        self._syncing_toolbar = False

    # ---- Painted toolbar icons --------------------------------------------
    def _bars_icon(self, color, kind):
        size = 18
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        rows = [3, 7, 11, 15]
        if kind == "list":
            for y in rows:
                painter.setBrush(QColor(color))
                painter.drawEllipse(QPointF(2.5, y), 1.1, 1.1)
                painter.drawLine(QPointF(6, y), QPointF(15, y))
        else:
            lengths = [14, 9, 13, 7]
            for y, length in zip(rows, lengths):
                if kind == "left":
                    x0 = 2
                elif kind == "right":
                    x0 = 16 - length
                else:
                    x0 = (size - length) / 2
                painter.drawLine(QPointF(x0, y), QPointF(x0 + length, y))
        painter.end()
        return QIcon(pixmap)

    def _moon_icon(self, color):
        size = 22
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        moon = QPainterPath()
        moon.addEllipse(QPointF(11, 11), 8, 8)
        shadow = QPainterPath()
        shadow.addEllipse(QPointF(14.5, 8), 8, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawPath(moon.subtracted(shadow))
        painter.end()
        return QIcon(pixmap)

    def _expand_icon(self, color):
        size = 18
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        c, ln, s = 3, 4, size
        painter.drawPolyline([QPointF(c, c + ln), QPointF(c, c), QPointF(c + ln, c)])
        painter.drawPolyline([QPointF(s - c - ln, c), QPointF(s - c, c), QPointF(s - c, c + ln)])
        painter.drawPolyline([QPointF(c, s - c - ln), QPointF(c, s - c), QPointF(c + ln, s - c)])
        painter.drawPolyline([QPointF(s - c - ln, s - c), QPointF(s - c, s - c), QPointF(s - c, s - c - ln)])
        painter.end()
        return QIcon(pixmap)

    def _star_icon(self, color, filled):
        size = 18
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx = cy = size / 2.0
        outer, inner = 7.4, 3.0
        path = QPainterPath()
        for i in range(10):
            radius = outer if i % 2 == 0 else inner
            angle = -math.pi / 2 + i * math.pi / 5
            point = QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle))
            path.moveTo(point) if i == 0 else path.lineTo(point)
        path.closeSubpath()
        if filled:
            painter.setBrush(QColor("#e8c06a"))  # warm gold when favorited
            pen = QPen(QColor("#e8c06a")); pen.setWidthF(1.0)
        else:
            painter.setBrush(Qt.GlobalColor.transparent)
            pen = QPen(QColor(color)); pen.setWidthF(1.4)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPath(path)
        painter.end()
        return QIcon(pixmap)

    def _refresh_icons(self, color):
        self._chrome_fg = color
        self.align_left_btn.setIcon(self._bars_icon(color, "left"))
        self.align_center_btn.setIcon(self._bars_icon(color, "center"))
        self.align_right_btn.setIcon(self._bars_icon(color, "right"))
        self.list_btn.setIcon(self._bars_icon(color, "list"))
        self.moon_btn.setIcon(self._moon_icon(color))
        self.fullscreen_btn.setIcon(self._expand_icon(color))
        self._update_fav_button()

    # ---- Character formatting ---------------------------------------------
    def _toggle_bold(self):
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Weight.Bold if self.bold_btn.isChecked() else QFont.Weight.Normal)
        self._merge_format(fmt)

    def _toggle_italic(self):
        fmt = QTextCharFormat()
        fmt.setFontItalic(self.italic_btn.isChecked())
        self._merge_format(fmt)

    def _toggle_underline(self):
        fmt = QTextCharFormat()
        fmt.setFontUnderline(self.underline_btn.isChecked())
        self._merge_format(fmt)

    def _toggle_strike(self):
        fmt = QTextCharFormat()
        fmt.setFontStrikeOut(self.strike_btn.isChecked())
        self._merge_format(fmt)

    def _align(self, alignment):
        self.editor.setAlignment(alignment)
        self.editor.setFocus()

    def _toggle_bullets(self):
        cursor = self.editor.textCursor()
        if cursor.currentList() is not None:
            return  # already a list; leave it be
        cursor.createList(QTextListFormat.Style.ListDisc)
        self.editor.setFocus()

    def _cycle_theme(self):
        names = list(THEMES)
        nxt = names[(names.index(self._current_theme) + 1) % len(names)]
        self._apply_theme(nxt)

    def _merge_format(self, fmt):
        """Apply a char format to the selection, or to future typing if none.

        When a format-only multi-selection is active (Ctrl+drag), apply the
        format to every gathered range in a single undo step instead.
        """
        editor = self.editor
        if getattr(editor, "_multi_ranges", None):
            anchor = editor.textCursor()
            anchor.beginEditBlock()
            doc = editor.document()
            for start, end in editor._multi_ranges:
                cursor = QTextCursor(doc)
                cursor.setPosition(start)
                cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
                cursor.mergeCharFormat(fmt)
            anchor.endEditBlock()
            editor._repaint_multi()  # positions unchanged; keep the highlights
            editor.setFocus()
            return
        cursor = editor.textCursor()
        cursor.mergeCharFormat(fmt)
        editor.mergeCurrentCharFormat(fmt)
        editor.setFocus()

    def _insert_columns(self, n):
        """Insert an n-column layout (a soft-bordered table) at the cursor.

        Each column is its own cell you can write in (Tab moves between them).
        Columns can't be nested inside a column. The dividers use a theme-matched
        tone; cell spacing gives each column its own boxed look.
        """
        editor = self.editor
        if editor is None:
            return
        if editor.textCursor().currentTable() is not None:
            return  # already inside columns — don't nest them
        theme = THEMES[self._current_theme]
        # Use the theme's glyph colour for the dividers — bold enough to see and
        # matches each theme. Existing columns are recoloured on theme change
        # via _refresh_column_borders.
        divider = QColor(theme["glyph_fg"])
        divider.setAlpha(200)
        fmt = QTextTableFormat()
        fmt.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
        fmt.setBorderBrush(QBrush(divider))
        fmt.setBorder(2)         # a touch thicker
        fmt.setCellPadding(14)   # roomier boxes
        fmt.setCellSpacing(6)    # gaps so each column reads as its own box
        fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100.0))
        fmt.setColumnWidthConstraints(
            [QTextLength(QTextLength.Type.PercentageLength, 100.0 / n) for _ in range(n)]
        )
        cursor = editor.textCursor()
        table = cursor.insertTable(1, n, fmt)
        # Give each column real vertical room to start with — don't be shy.
        for col in range(n):
            table.cellAt(0, col).firstCursorPosition().insertText("\n\n\n\n\n")
        # Drop the cursor into the first column so the user can start typing.
        editor.setTextCursor(table.cellAt(0, 0).firstCursorPosition())
        editor.setFocus()

    def _insert_image(self):
        """Insert a picture at the cursor, embedded in the note so it stays
        self-contained (the image travels inside the .mnote, like Word)."""
        editor = self.editor
        if editor is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Insert Image",
            "",
            "Images (*.png *.jpg *.jpeg *.gif *.bmp *.webp);;All Files (*)",
        )
        if not path:
            return
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(self, "MoonScribe", "Sorry, that image couldn't be loaded.")
            return
        html = image_to_html(image)
        if html:
            editor.textCursor().insertHtml(html)
            editor.setFocus()

    def _image_cursor(self):
        """A FORWARD cursor selecting the image at/next to the caret, or None.

        Forward (anchor before, position after) matters — mergeCharFormat doesn't
        apply reliably to a backward selection.
        """
        editor = self.editor
        if editor is None:
            return None
        pos = editor.textCursor().position()
        for start in (pos, pos - 1):  # the char at the caret, or just before it
            if start < 0:
                continue
            probe = editor.textCursor()
            probe.setPosition(start)
            moved = probe.movePosition(
                QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor
            )
            if moved and probe.hasSelection() and probe.charFormat().isImageFormat():
                return probe
        return None

    def _image_cursor_at(self, pos):
        """A forward cursor selecting the image under a viewport point, or None."""
        editor = self.editor
        if editor is None:
            return None
        click = editor.cursorForPosition(pos).position()
        for start in (click, click - 1):
            if start < 0:
                continue
            probe = editor.textCursor()
            probe.setPosition(start)
            moved = probe.movePosition(
                QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor
            )
            if moved and probe.hasSelection() and probe.charFormat().isImageFormat():
                return probe
        return None

    def _remove_image(self, probe):
        """Delete the image the given cursor selects (kept safe via edit block)."""
        editor = self.editor
        if editor is None or probe is None:
            return
        cursor = editor.textCursor()
        cursor.beginEditBlock()
        cursor.setPosition(probe.selectionStart())
        cursor.setPosition(probe.selectionEnd(), QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        editor.setFocus()

    def _resize_image(self, probe=None):
        """Resize an image with a live width slider (the one at the caret, or a
        given one from the right-click menu)."""
        if probe is None:
            probe = self._image_cursor()
        if probe is None:
            QMessageBox.information(
                self, "MoonScribe",
                "Right-click an image and choose Resize image (or click next to it first).",
            )
            return
        fmt = probe.charFormat().toImageFormat()
        # Natural size (for aspect + a sensible max) from the embedded data.
        aspect, natural_w = 1.0, 620
        name = fmt.name()
        if name.startswith("data:") and "," in name:
            try:
                natural = QImage.fromData(base64.b64decode(name.split(",", 1)[1]))
                if not natural.isNull() and natural.width() > 0:
                    natural_w = natural.width()
                    aspect = natural.height() / natural.width()
            except Exception:
                pass
        current = int(fmt.width()) or natural_w

        dialog = QDialog(self)
        dialog.setWindowTitle("Resize image")
        theme = THEMES[self._current_theme]
        dialog.setStyleSheet(
            f"QDialog {{ background: {theme['chrome_bottom']}; }}"
            f"QLabel {{ color: {theme['chrome_fg']}; background: transparent; }}"
            f"QSlider::groove:horizontal {{ height: 4px; background: {theme['scrollbar']}; border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {theme['accent']}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0;"
            f" background: {theme['accent']}; border-radius: 8px; }}"
            f"QPushButton {{ background: {theme['surface']}; color: {theme['chrome_fg']};"
            f" border: 1px solid {theme['border']}; border-radius: 6px; padding: 6px 16px; }}"
            f"QPushButton:hover {{ background: {theme['button_hover']}; }}"
        )
        layout = QVBoxLayout(dialog)
        label = QLabel(f"Width: {current} px")
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setMinimum(60)
        slider.setMaximum(max(natural_w, current, 200))
        slider.setValue(min(current, slider.maximum()))
        layout.addWidget(label)
        layout.addWidget(slider)
        done = QPushButton("Done")
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)

        def on_change(value):
            label.setText(f"Width: {value} px")
            new_fmt = probe.charFormat().toImageFormat()
            new_fmt.setWidth(value)
            new_fmt.setHeight(int(value * aspect))
            probe.mergeCharFormat(new_fmt)

        slider.valueChanged.connect(on_change)
        dialog.exec()
        self.editor.setFocus()

    def _remove_columns(self):
        """Remove the column layout the cursor is in, keeping the text.

        Each column's text is pulled out into normal paragraphs (in order), then
        the table is deleted — so the writing survives, just un-columned.
        """
        editor = self.editor
        if editor is None:
            return
        table = editor.textCursor().currentTable()
        if table is None:
            return  # not inside a columns block
        # Collect each column's text before removing (order preserved). Use the
        # cells' own cursors — safe, unlike a detached QTextCursor(document).
        chunks = []
        for col in range(table.columns()):
            cell = table.cellAt(0, col)
            picker = cell.firstCursorPosition()
            picker.setPosition(
                cell.lastCursorPosition().position(), QTextCursor.MoveMode.KeepAnchor
            )
            text = picker.selection().toPlainText().strip()
            if text:
                chunks.append(text)
        first, last = table.firstPosition(), table.lastPosition()
        # Delete the whole table frame using the EDITOR's cursor inside an edit
        # block (a detached document cursor crashes Qt here).
        cursor = editor.textCursor()
        cursor.beginEditBlock()
        cursor.setPosition(max(0, first - 1))
        cursor.setPosition(last + 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        if chunks:
            cursor.insertText("\n\n".join(chunks))
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        editor.setFocus()

    def _set_column_color(self):
        """Let the user colour the dividers of the columns block they're in.

        The chosen colour is stored on the note's table (so it saves with the
        note) and is exempt from theme-recolouring — it stays the user's colour.
        """
        editor = self.editor
        if editor is None:
            return
        table = editor.textCursor().currentTable()
        if table is None:
            QMessageBox.information(
                self, "Column color",
                "Put your cursor inside a columns block first, then pick a "
                "colour for its dividers.",
            )
            return
        current = table.format().borderBrush().color()
        if not current.isValid():
            current = QColor(THEMES[self._current_theme]["glyph_fg"])
        color = ColorPickerDialog.get_color(
            self, "Column color", THEMES[self._current_theme],
            current, COLOR_PALETTE, self._recent_colors,
        )
        if not color.isValid():
            return
        self._record_recent_color(color)
        fmt = table.format()
        fmt.setBorderBrush(QBrush(color))
        table.setFormat(fmt)
        editor.document().setModified(True)
        editor.setFocus()

    def _refresh_column_borders(self, color):
        """Recolour theme-default column dividers to match the current theme.

        The divider colour is stored in each note's table, so switching themes
        wouldn't update it on its own — this repaints column blocks across the
        open tabs to the new theme's glyph colour.  Dividers the user has given
        their own colour (via "Column color…") are left untouched.
        """
        tint = QColor(color)
        tint.setAlpha(200)
        brush = QBrush(tint)
        for editor in self._all_editors():
            for frame in editor.document().rootFrame().childFrames():
                if isinstance(frame, QTextTable):
                    cur = frame.format().borderBrush().color()
                    if (cur.red(), cur.green(), cur.blue()) not in _THEME_GLYPH_RGBS:
                        continue  # a user-chosen colour — keep it
                    fmt = frame.format()
                    fmt.setBorderBrush(brush)
                    frame.setFormat(fmt)

    def _on_font_selected(self, family):
        self._apply_family(family)
        self._last_font = family
        self._record_recent(family)
        self._update_fav_button()

    def _restore_last_font(self):
        """Resume typing in the font used at the end of the last session."""
        family = self._last_font
        if not family or family not in self.font_box._families:
            return
        self.font_box.set_current_family(family)
        self._apply_family(family)

    def _apply_family(self, family):
        if getattr(self, "_syncing_toolbar", False):
            return
        fmt = QTextCharFormat()
        fmt.setFontFamilies([family])
        self._merge_format(fmt)
        if not self.editor.textCursor().hasSelection() and not self.editor.has_multi():
            self._base_font.setFamily(family)
            # Only set the document default while empty — otherwise this would
            # retroactively re-font text already typed without an explicit
            # family. Future typing uses this family via mergeCurrentCharFormat.
            if self.editor.document().isEmpty():
                self.editor.document().setDefaultFont(self._base_font)

    def _record_recent(self, family):
        recents = self._recent_fonts
        if family in recents:
            recents.remove(family)
        recents.insert(0, family)
        del recents[self.RECENT_MAX:]
        self.font_box.set_lists(self._fav_fonts, recents)
        self.font_box.set_current_family(family)
        self._save_font_prefs()

    def _toggle_favorite(self):
        family = self.font_box.current_family()
        if not family:
            return
        if family in self._fav_fonts:
            self._fav_fonts.remove(family)
        else:
            self._fav_fonts.append(family)
            self._fav_fonts.sort(key=str.lower)
        self.font_box.set_lists(self._fav_fonts, self._recent_fonts)
        self.font_box.set_current_family(family)
        self._update_fav_button()
        self._save_font_prefs()

    def _on_font_favorite_toggled(self, family, is_fav):
        """A star was clicked inside the dropdown — the combo already updated the
        shared favorites list; just persist it and refresh the toolbar ★."""
        self._save_font_prefs()
        self._update_fav_button()

    def _update_fav_button(self):
        family = self.font_box.current_family()
        is_fav = family in self._fav_fonts
        self.fav_btn.setIcon(self._star_icon(getattr(self, "_chrome_fg", "#ffffff"), is_fav))
        self.fav_btn.setToolTip("Remove from favorites" if is_fav else "Add to favorites")

    def _save_font_prefs(self):
        self._settings.setValue("fonts/favorites", self._fav_fonts)
        self._settings.setValue("fonts/recent", self._recent_fonts)
        self._settings.setValue("fonts/last", self._last_font)
        self._settings.setValue("fonts/collections", json.dumps(self._font_collections))

    def _load_custom_fonts(self):
        """Register any fonts the user has imported, so they're available again."""
        try:
            folder = _custom_fonts_dir()
            for name in os.listdir(folder):
                if name.lower().endswith((".ttf", ".otf", ".ttc")):
                    QFontDatabase.addApplicationFont(os.path.join(folder, name))
        except OSError:
            pass

    def _apply_size(self, text):
        try:
            size = float(text)
        except ValueError:
            return
        if size <= 0:
            return
        fmt = QTextCharFormat()
        fmt.setFontPointSize(size)
        self._merge_format(fmt)
        # Pasted web/ChatGPT titles carry a leftover pixel size that would
        # override the point size we just set — clear it on the affected text so
        # the change actually takes (covers content pasted before this fix too).
        editor = self.editor
        if getattr(editor, "_multi_ranges", None):
            for rng_start, rng_end in editor._multi_ranges:
                normalize_pasted_font_sizes(
                    editor.document(), rng_start, rng_end, keep_point_size=True
                )
        else:
            sel = editor.textCursor()
            if sel.hasSelection():
                normalize_pasted_font_sizes(
                    editor.document(), sel.selectionStart(), sel.selectionEnd(),
                    keep_point_size=True,
                )
        if not self.editor.textCursor().hasSelection() and not self.editor.has_multi():
            self._base_font.setPointSizeF(size)
            # Only push the base font onto the document as its default while it's
            # still empty. Doing it once there's text would retroactively resize
            # everything already typed without an explicit size (the "font/size
            # changes when I hit Enter" bug). Future typing still uses this size
            # via mergeCurrentCharFormat above.
            if self.editor.document().isEmpty():
                self.editor.document().setDefaultFont(self._base_font)

    def _make_color_button(self, glyph, label, on_click, on_set, on_choose,
                           on_clear=None, clear_label="Clear"):
        """A colour button: main click re-applies the last colour; the ▾ opens a
        palette of swatches (plus "More…" for the full picker). A swatch bar
        under the glyph shows the loaded colour.  When on_clear is given, the
        menu also offers a "remove colour" item (used by Highlight)."""
        btn = QToolButton()
        btn.setAutoRaise(True)
        btn.setFixedSize(48, 34)
        btn.setIconSize(QSize(22, 22))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        btn.setToolTip(f"{label} — click to re-apply; use the ▾ for the palette")

        menu = QMenu(btn)
        palette = QWidget()
        pbox = QVBoxLayout(palette)
        pbox.setContentsMargins(8, 8, 8, 6)
        pbox.setSpacing(5)

        # "None" swatch (a box with a slash) — same size as the others, used to
        # remove a highlight.  Only shown when the button supports clearing.
        if on_clear is not None:
            none_row = QHBoxLayout()
            none_row.setContentsMargins(0, 0, 0, 0)
            none_row.setSpacing(4)
            none_btn = QToolButton()
            none_btn.setFixedSize(20, 20)
            none_btn.setToolTip(clear_label)
            none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            none_btn.setIcon(self._none_swatch_icon())
            none_btn.setIconSize(QSize(20, 20))
            none_btn.setStyleSheet(
                "QToolButton { background: #2b2b33;"
                " border: 1px solid rgba(130,130,130,0.6); border-radius: 4px; }"
                "QToolButton:hover { border: 2px solid #aaaaaa; }"
            )
            none_btn.clicked.connect(
                lambda _=False, m=menu: (on_clear(), m.hide())
            )
            none_row.addWidget(none_btn)
            none_row.addStretch(1)
            pbox.addLayout(none_row)

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        cols = COLOR_PALETTE_COLS
        for i, hexc in enumerate(COLOR_PALETTE):
            swatch = QToolButton()
            swatch.setFixedSize(20, 20)
            swatch.setToolTip(hexc)
            swatch.setCursor(Qt.CursorShape.PointingHandCursor)
            swatch.setStyleSheet(
                f"QToolButton {{ background: {hexc};"
                " border: 1px solid rgba(130,130,130,0.6); border-radius: 4px; }"
                "QToolButton:hover { border: 2px solid #aaaaaa; }"
            )
            swatch.clicked.connect(
                lambda _=False, c=hexc, m=menu: (on_set(QColor(c)), m.hide())
            )
            grid.addWidget(swatch, i // cols, i % cols)
        pbox.addWidget(grid_host)

        swatches = QWidgetAction(menu)
        swatches.setDefaultWidget(palette)
        menu.addAction(swatches)
        menu.addSeparator()
        menu.addAction("Color wheel…").triggered.connect(lambda: on_choose())

        btn.setMenu(menu)
        btn.clicked.connect(on_click)
        btn._glyph = glyph
        btn._swatch_color = None
        self._refresh_color_button(btn)
        return btn

    def _color_icon(self, glyph, fg, swatch):
        """Paint the A / pencil glyph with a colour swatch bar beneath it."""
        scale = 2
        w = h = 22
        pixmap = QPixmap(w * scale, h * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont()
        font.setPixelSize(int(14 * scale))
        painter.setFont(font)
        painter.setPen(QColor(fg))
        painter.drawText(
            0, 0, w * scale, int((h - 4) * scale),
            Qt.AlignmentFlag.AlignCenter, glyph,
        )
        bar = QRectF(3 * scale, (h - 5) * scale, (w - 6) * scale, 3 * scale)
        if swatch:
            painter.fillRect(bar, QColor(swatch))
        else:
            faint = QColor(fg); faint.setAlpha(70)
            painter.fillRect(bar, faint)
        painter.end()
        return QIcon(pixmap)

    def _refresh_color_button(self, btn):
        fg = THEMES[self._current_theme]["chrome_fg"]
        btn.setIcon(self._color_icon(btn._glyph, fg, btn._swatch_color))

    def _none_swatch_icon(self, size=20):
        """A light diagonal slash (the 'no colour' mark) on a dark box."""
        scale = 2
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#e6e6e6"))
        pen.setWidth(2 * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        m = 3 * scale
        p.drawLine(m, size * scale - m, size * scale - m, m)  # bottom-left → top-right
        p.end()
        return QIcon(pm)

    def _record_recent_color(self, color):
        """Remember a colour at the front of the shared recent list (deduped)."""
        hexc = color.name().upper()
        recents = self._recent_colors
        if hexc in recents:
            recents.remove(hexc)
        recents.insert(0, hexc)
        del recents[16:]
        self._settings.setValue("colors/recent", recents)

    def _set_text_color(self, color):
        self._last_text_color = color
        self._record_recent_color(color)
        self.text_color_btn._swatch_color = color.name()
        self._refresh_color_button(self.text_color_btn)
        fmt = QTextCharFormat()
        fmt.setForeground(color)
        self._merge_format(fmt)

    def _apply_text_color(self):
        # Main click: re-apply the last colour, or (first time) open the palette.
        if self._last_text_color is None:
            self.text_color_btn.showMenu()
        else:
            fmt = QTextCharFormat()
            fmt.setForeground(self._last_text_color)
            self._merge_format(fmt)

    def _choose_text_color(self):
        initial = self._last_text_color or QColor(Qt.GlobalColor.black)
        color = ColorPickerDialog.get_color(
            self, "Text color", THEMES[self._current_theme],
            initial, COLOR_PALETTE, self._recent_colors,
        )
        if color.isValid():
            self._set_text_color(color)

    def _set_highlight_color(self, color):
        self._last_highlight_color = color
        self._record_recent_color(color)
        self.highlight_btn._swatch_color = color.name()
        self._refresh_color_button(self.highlight_btn)
        fmt = QTextCharFormat()
        fmt.setBackground(color)
        self._merge_format(fmt)

    def _clear_highlight(self):
        """Remove any highlight from the selection (back to no highlight)."""
        fmt = QTextCharFormat()
        fmt.setBackground(QBrush(Qt.BrushStyle.NoBrush))
        self._merge_format(fmt)

    def _apply_highlight_color(self):
        if self._last_highlight_color is None:
            self.highlight_btn.showMenu()
        else:
            fmt = QTextCharFormat()
            fmt.setBackground(self._last_highlight_color)
            self._merge_format(fmt)

    def _choose_highlight_color(self):
        initial = self._last_highlight_color or QColor(Qt.GlobalColor.yellow)
        color = ColorPickerDialog.get_color(
            self, "Highlight color", THEMES[self._current_theme],
            initial, COLOR_PALETTE, self._recent_colors,
        )
        if color.isValid():
            self._set_highlight_color(color)

    def _sync_toolbar(self, fmt):
        """Reflect the format under the cursor in the toolbar controls."""
        if not hasattr(self, "font_box"):  # toolbar not built yet (early setup)
            return
        self._syncing_toolbar = True
        families = fmt.fontFamilies()
        if families:
            self.font_box.set_current_family(families[0])
            self._update_fav_button()
        size = fmt.fontPointSize()
        if size > 0:
            self.size_box.setCurrentText(str(int(size)))

        self.bold_btn.setChecked(fmt.fontWeight() >= QFont.Weight.Bold.value)
        self.italic_btn.setChecked(fmt.fontItalic())
        self.underline_btn.setChecked(fmt.fontUnderline())
        self.strike_btn.setChecked(fmt.fontStrikeOut())

        alignment = self.editor.alignment()
        self.align_left_btn.setChecked(bool(alignment & Qt.AlignmentFlag.AlignLeft))
        self.align_center_btn.setChecked(bool(alignment & Qt.AlignmentFlag.AlignCenter))
        self.align_right_btn.setChecked(bool(alignment & Qt.AlignmentFlag.AlignRight))
        self._syncing_toolbar = False

    # ---- Emoji bar ---------------------------------------------------------
    def _build_emoji_bar(self):
        self.addToolBarBreak()  # put the emoji strip on its own row

        emoji_toolbar = QToolBar("Emoji")
        emoji_toolbar.setMovable(False)
        self.addToolBar(emoji_toolbar)

        self._emoji_font = QFont()
        self._emoji_font.setPointSize(18)  # larger glyphs, easier to see

        container = QWidget()
        container.setObjectName("emojiStrip")
        container.setFixedHeight(64)  # one row
        row = QHBoxLayout(container)
        row.setContentsMargins(8, 6, 8, 6)
        row.setSpacing(8)

        # Recently used cluster (left) — hidden until the first emoji is used.
        self._recent_emoji_widget = QWidget()
        self._recent_emoji_layout = QHBoxLayout(self._recent_emoji_widget)
        self._recent_emoji_layout.setContentsMargins(0, 0, 0, 0)
        self._recent_emoji_layout.setSpacing(5)
        row.addWidget(self._recent_emoji_widget)

        self._emoji_divider = QFrame()
        self._emoji_divider.setObjectName("emojiDivider")
        self._emoji_divider.setFixedWidth(2)
        row.addWidget(self._emoji_divider)

        # Full emoji list (right, horizontally scrollable).
        strip = QWidget()
        strip.setObjectName("emojiFull")
        full_layout = QHBoxLayout(strip)
        full_layout.setContentsMargins(0, 0, 0, 0)
        full_layout.setSpacing(5)
        for emoji in EMOJIS:
            full_layout.addWidget(self._emoji_button(emoji))

        scroll = HorizontalScrollArea()
        scroll.setWidget(strip)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        row.addWidget(scroll, 1)
        self._emoji_scroll = scroll  # kept so inserts don't jolt its scroll pos

        emoji_toolbar.addWidget(container)
        self._rebuild_recent_emojis()

    def _emoji_button(self, emoji):
        button = QToolButton()
        button.setText(emoji)
        button.setFont(self._emoji_font)
        button.setAutoRaise(True)
        button.setFixedSize(40, 40)
        button.clicked.connect(lambda _, e=emoji: self._insert_emoji(e))
        return button

    def _insert_emoji(self, emoji):
        self._insert_text(emoji)
        self._record_recent_emoji(emoji)

    def _record_recent_emoji(self, emoji):
        recents = self._recent_emojis
        if emoji in recents:
            recents.remove(emoji)
        recents.insert(0, emoji)
        del recents[self.EMOJI_RECENT_MAX:]
        self._settings.setValue("emojis/recent", recents)
        self._rebuild_recent_emojis()

    def _rebuild_recent_emojis(self):
        # Rebuilding the left "recently used" cluster relayouts the whole emoji
        # row, which otherwise snaps the full strip's horizontal scroll back
        # toward the start — so a click on a far-right emoji would jolt you away
        # from where you were browsing.  Remember the scroll position and put it
        # back once the relayout settles.
        bar = self._emoji_scroll.horizontalScrollBar() if hasattr(self, "_emoji_scroll") else None
        keep = bar.value() if bar is not None else 0

        layout = self._recent_emoji_layout
        while layout.count():
            widget = layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()
        for emoji in self._recent_emojis:
            layout.addWidget(self._emoji_button(emoji))
        has_recent = bool(self._recent_emojis)
        self._recent_emoji_widget.setVisible(has_recent)
        self._emoji_divider.setVisible(has_recent)

        if bar is not None:
            # Defer: the row relayout (and deleteLater of old buttons) finishes
            # on the next loop, so restore after that to make it stick.
            QTimer.singleShot(0, lambda b=bar, v=keep: b.setValue(v))

    def _insert_text(self, text):
        self.editor.insertPlainText(text)
        self.editor.setFocus()

    # ---- Glyph bar ---------------------------------------------------------
    def _build_glyph_bar(self):
        self.addToolBarBreak()  # put the glyph strip on its own row, below emoji

        glyph_toolbar = QToolBar("Glyphs")
        glyph_toolbar.setMovable(False)
        self.addToolBar(glyph_toolbar)

        glyph_font = QFont()
        glyph_font.setPointSize(16)

        container = QWidget()
        container.setObjectName("glyphStrip")
        outer = QVBoxLayout(container)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # The glyph rows live in a collapsible body; a gentle chevron handle
        # below tucks them away and brings them back with one soft button.
        body = QWidget()
        body.setFixedHeight(92)  # two rows plus the horizontal scrollbar
        row = QHBoxLayout(body)
        row.setContentsMargins(8, 5, 8, 5)
        row.setSpacing(0)

        # Two-row grid, filled column-major so horizontal scrolling reads left→right.
        strip = QWidget()
        strip.setObjectName("glyphFull")
        grid = QGridLayout(strip)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(4)
        for index, glyph in enumerate(GLYPHS):
            button = QToolButton()
            button.setText(glyph)
            button.setFont(glyph_font)
            button.setAutoRaise(True)
            button.setFixedSize(34, 34)
            button.clicked.connect(lambda _, g=glyph: self._insert_text(g))
            grid.addWidget(button, index % 2, index // 2)  # two rows

        scroll = HorizontalScrollArea()
        scroll.setWidget(strip)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        row.addWidget(scroll, 1)
        outer.addWidget(body)
        self._glyph_body = body

        # Soft double-chevron handle, centred at the bottom, to collapse/expand.
        handle = QWidget()
        handle.setObjectName("glyphHandle")
        handle.setFixedHeight(16)
        handle_row = QHBoxLayout(handle)
        handle_row.setContentsMargins(0, 0, 0, 2)
        handle_row.setSpacing(0)
        self.glyph_chevron = QToolButton()
        self.glyph_chevron.setObjectName("glyphChevron")
        self.glyph_chevron.setAutoRaise(True)
        self.glyph_chevron.setFixedSize(50, 14)
        self.glyph_chevron.setIconSize(QSize(26, 12))
        self.glyph_chevron.setCursor(Qt.CursorShape.PointingHandCursor)
        self.glyph_chevron.setToolTip("Hide glyph panel")
        self.glyph_chevron.clicked.connect(self._toggle_glyph_panel)
        handle_row.addStretch(1)
        handle_row.addWidget(self.glyph_chevron)
        handle_row.addStretch(1)
        outer.addWidget(handle)

        glyph_toolbar.addWidget(container)
        self.glyph_toolbar = glyph_toolbar

        # Format menu entry to show/hide the whole strip (the chevron just
        # collapses the rows, leaving the handle reachable).
        toggle = glyph_toolbar.toggleViewAction()
        toggle.setText("Show &Glyph Panel")
        self.format_menu.addAction(toggle)

    def _toggle_glyph_panel(self):
        """Collapse the glyph rows to just the handle, or bring them back."""
        show = self._glyph_body.isHidden()
        self._glyph_body.setVisible(show)
        self.glyph_chevron.setToolTip("Hide glyph panel" if show else "Show glyph panel")
        self._refresh_glyph_chevron()

    def _refresh_glyph_chevron(self):
        if not hasattr(self, "glyph_chevron"):
            return
        color = THEMES[self._current_theme]["chrome_fg"]
        pointing_up = self._glyph_body.isHidden()  # up = "bring the panel back"
        self.glyph_chevron.setIcon(self._chevron_icon(color, pointing_up))

    def _chevron_icon(self, color, up):
        """A soft double chevron (two stacked), pointing up or down."""
        scale = 2
        w, h = 26, 12
        pixmap = QPixmap(w * scale, h * scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color))
        pen.setWidthF(1.5 * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = w * scale / 2
        half = 5 * scale   # half-width of each chevron
        dip = 3 * scale    # depth of the V
        for top in (2 * scale, 6 * scale):  # two stacked chevrons
            if up:
                painter.drawLine(QPointF(cx - half, top + dip), QPointF(cx, top))
                painter.drawLine(QPointF(cx, top), QPointF(cx + half, top + dip))
            else:
                painter.drawLine(QPointF(cx - half, top), QPointF(cx, top + dip))
                painter.drawLine(QPointF(cx, top + dip), QPointF(cx + half, top))
        painter.end()
        return QIcon(pixmap)

    # ---- Status bar --------------------------------------------------------
    def _build_status_bar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)

        self.branding = BrandingLabel()
        bar.addWidget(self.branding)

        self.count_label = QLabel()
        self.count_label.setObjectName("countLabel")
        bar.addPermanentWidget(self.count_label)

        self.fullscreen_btn = QToolButton()
        self.fullscreen_btn.setToolTip("Toggle full screen")
        self.fullscreen_btn.setAutoRaise(True)
        self.fullscreen_btn.setFixedSize(28, 28)
        self.fullscreen_btn.setIconSize(QSize(16, 16))
        self.fullscreen_btn.clicked.connect(self._toggle_fullscreen)
        bar.addPermanentWidget(self.fullscreen_btn)

        self._update_counts()  # per-editor textChanged is wired in _new_editor

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _update_counts(self):
        if self.editor is None or not hasattr(self, "count_label"):
            return
        text = self.editor.toPlainText()
        # A word must contain at least one letter or digit, so a lone emoji
        # or stray punctuation isn't counted as a word.
        words = sum(1 for token in text.split() if any(ch.isalnum() for ch in token))
        chars = len(text)
        self.count_label.setText(f"Words: {words} | Characters: {chars}")

    # ---- Themes ------------------------------------------------------------
    def _build_theme_menu(self):
        theme_menu = self.format_menu.addMenu("&Theme")
        group = QActionGroup(self)
        group.setExclusive(True)
        self.theme_actions = {}
        for name in THEMES:
            action = QAction(name, self, checkable=True)
            action.setChecked(name == self._current_theme)
            action.triggered.connect(lambda _, n=name: self._apply_theme(n))
            group.addAction(action)
            theme_menu.addAction(action)
            self.theme_actions[name] = action

    # ---- Cosmic editor scene ----------------------------------------------
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            theme = THEMES[self._current_theme]
            editor = self.editor
            if editor is not None and obj is editor.viewport():
                if theme["cosmic"]:
                    self._refresh_cosmic_canvas(editor)
                elif theme.get("starfield"):
                    self._refresh_editor_starfield(editor)
        return super().eventFilter(obj, event)

    def _refresh_editor_starfield(self, editor=None, force=False):
        """Paint the gradient + starfield onto an editor's background.

        Pastel Moon's writing area shows the same starry sky as the panels. We
        paint it straight onto the editor's Base brush (the reliable technique
        Cosmic uses for its nebula), so it looks identical on every machine
        instead of depending on the editor happening to be see-through."""
        editor = editor or self.editor
        if editor is None:
            return
        viewport = editor.viewport()
        width, height = viewport.width(), viewport.height()
        if width <= 0 or height <= 0:
            return
        if not force and getattr(editor, "_canvas_size", None) == (width, height):
            return
        editor._canvas_size = (width, height)

        scene = self._paint_window_backdrop(THEMES[self._current_theme], width, height)
        palette = viewport.palette()
        palette.setBrush(QPalette.ColorRole.Base, QBrush(scene))
        viewport.setPalette(palette)
        viewport.update()

    def _refresh_cosmic_canvas(self, editor=None, force=False):
        """Repaint the nebula scene to fit the given editor's viewport exactly.

        Each tab keeps its own painted Base brush (cached on the editor), so
        switching notes shows the scene correctly sized for that tab."""
        editor = editor or self.editor
        if editor is None:
            return
        viewport = editor.viewport()
        width, height = viewport.width(), viewport.height()
        if width <= 0 or height <= 0:
            return
        if not force and getattr(editor, "_canvas_size", None) == (width, height):
            return
        editor._canvas_size = (width, height)

        scene = self._paint_cosmic_scene(width, height)
        palette = viewport.palette()
        palette.setBrush(QPalette.ColorRole.Base, QBrush(scene))
        viewport.setPalette(palette)
        viewport.update()

    def _paint_cosmic_scene(self, width, height):
        """Composite the Cosmic background from the artwork asset.

        The image is scaled proportionally and anchored bottom-right (keeping the
        crescent moon as the focal point), faded into a dark base so its edges melt
        away with no hard seam, then dimmed with a subtle overlay for text contrast.
        """
        base = QColor("#0d0a1c")
        pixmap = QPixmap(width, height)
        pixmap.fill(base)

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

        if not self._cosmic_art.isNull():
            # Scale proportionally to cover the viewport, anchored to bottom-right.
            scaled = self._cosmic_art.scaled(
                width,
                height,
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            # Near-full opacity keeps the nebula and stars crisp and vivid.
            painter.setOpacity(0.96)
            painter.drawPixmap(width - scaled.width(), height - scaled.height(), scaled)
            painter.setOpacity(1.0)

            # Vignette fade centred on the moon: clear at the focal point, melting
            # into the dark base toward the top-left where the text sits, so the
            # writing keeps contrast while the moon and stars stay bright.
            focal = QPointF(width * 0.82, height * 0.72)
            fade = QRadialGradient(focal, max(width, height) * 1.05)
            near = QColor(base); near.setAlpha(0)
            mid = QColor(base); mid.setAlpha(40)
            far = QColor(base); far.setAlpha(215)
            fade.setColorAt(0.0, near)
            fade.setColorAt(0.55, mid)
            fade.setColorAt(1.0, far)
            painter.fillRect(0, 0, width, height, QBrush(fade))

        # Whisper-thin overlay just to floor the contrast; light enough that the
        # artwork stays delightful rather than dulled.
        overlay = QColor("#0a0916")
        overlay.setAlpha(45)
        painter.fillRect(0, 0, width, height, overlay)

        painter.end()
        return pixmap

    # ---- Painted window backdrop (gradient + starfield) --------------------
    def paintEvent(self, event):
        """Paint the themed backdrop behind the panels, if the theme has one.

        The opaque panels sit on top, so this reads only through the gaps and
        margins — a soft pastel sky the panel "cards" float on. Non-backdrop
        themes fall through to the normal stylesheet background.
        """
        theme = THEMES[self._current_theme]
        if theme.get("starfield"):
            width, height = self.width(), self.height()
            if self._bg_size != (width, height) or self._bg_pixmap is None:
                self._bg_pixmap = self._paint_window_backdrop(theme, width, height)
                self._bg_size = (width, height)
            painter = QPainter(self)
            painter.drawPixmap(0, 0, self._bg_pixmap)
            painter.end()
        else:
            super().paintEvent(event)

    def _paint_window_backdrop(self, theme, width, height):
        """Render the horizontal gradient + a dense, size-varied starfield.

        A fixed seed keeps the pattern stable across repaints; a coarse cell
        grid enforces spacing (so no two stars touch) in O(1) per star. Star
        count scales with the window area, so the density holds at any size.
        Density thins slightly toward the pale left and gathers toward the
        lavender right, with a few larger, brighter sparkles mixed in.
        """
        pixmap = QPixmap(max(1, width), max(1, height))
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        gradient = QLinearGradient(0, 0, width, 0)
        for stop, color in theme["window_gradient"]:
            gradient.setColorAt(stop, QColor(color))
        painter.fillRect(0, 0, width, height, QBrush(gradient))

        rng = random.Random(20260804)  # deterministic field
        cell = 7
        occupied = set()
        target = int(width * height / 750)
        painter.setPen(Qt.PenStyle.NoPen)
        placed = attempts = 0
        while placed < target and attempts < target * 6:
            attempts += 1
            x = rng.random() * width
            y = rng.random() * height
            if rng.random() > 0.5 + 0.5 * (x / width):  # denser toward the right
                continue
            key = (int(x // cell), int(y // cell))
            if key in occupied:  # keeps them from touching
                continue
            occupied.add(key)
            bucket = rng.random()
            if bucket < 0.78:
                radius = 0.6 + rng.random() * 1.2
            elif bucket < 0.95:
                radius = 1.9 + rng.random() * 1.4
            else:
                radius = 3.4 + rng.random() * 1.9
            opacity = (0.55 + 0.45 * (x / width)) * (0.7 + rng.random() * 0.3)
            color = QColor(255, 255, 255)
            color.setAlphaF(min(1.0, opacity))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QPointF(x, y), radius, radius)
            placed += 1

        painter.end()
        return pixmap

    def _apply_editor_appearance(self, theme):
        """Apply the theme's editor colours/background to every open tab."""
        for editor in self._all_editors():
            self._apply_editor_appearance_one(editor, theme)

    def _apply_editor_appearance_one(self, editor, theme):
        """Set one editor's text/placeholder/selection colours and background."""
        palette = editor.palette()
        palette.setColor(QPalette.ColorRole.Text, QColor(theme["editor_fg"]))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme["placeholder"]))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(theme["sel_bg"]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(theme["sel_fg"]))
        palette.setColor(QPalette.ColorRole.Base, QColor(theme["editor_bg"]))
        editor.setPalette(palette)

        if theme["cosmic"]:
            editor._canvas_size = None  # force a repaint at the current size
            self._refresh_cosmic_canvas(editor, force=True)
        elif theme.get("starfield"):
            editor._canvas_size = None  # force a repaint at the current size
            self._refresh_editor_starfield(editor, force=True)
        else:
            viewport = editor.viewport()
            vpal = viewport.palette()
            vpal.setColor(QPalette.ColorRole.Base, QColor(theme["editor_bg"]))
            viewport.setPalette(vpal)

    def _apply_theme(self, name):
        theme = THEMES[name]
        self._current_theme = name

        chrome_bg = (
            "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
            f"stop:0 {theme['chrome_top']}, stop:1 {theme['chrome_bottom']})"
        )
        # Cosmic gives every panel its own dark-navy gradient, a thin violet
        # panel line, small gaps between panels, and lighter option boxes.
        # Other themes keep their clean gradient / flush surfaces.
        if theme["cosmic"]:
            panel_grad = (
                "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 #030515, stop:1 #050717)"
            )
            optbox_grad = (
                "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 #0f0c22, stop:1 #0a091d)"
            )
            # Emoji strip fades from dark navy at the top to a dark purple at
            # the bottom — subtle but visible.
            emoji_grad = (
                "qlineargradient(x1:0, y1:0, x2:0, y2:1, "
                "stop:0 #050718, stop:1 #1a1036)"
            )
            chrome_fill = f"background: {panel_grad};"
            emoji_fill = f"background: {emoji_grad};"
            combo_fill = f"background: {optbox_grad};"
            panel_line = "#301f58"
            bar_edge = f"border: 1px solid {panel_line}; border-radius: 8px;"
            bar_margin = "margin: 3px 5px;"
            window_bg = "#020310"
            divider_col = "#4b3a7d"
        elif theme.get("panel_cards"):
            # Pastel-Moon style: pale carded panels with a double outline and
            # small gaps, floating on a painted gradient + starfield backdrop.
            chrome_fill = f"background: {chrome_bg};"
            emoji_fill = f"background-color: {theme['surface']};"
            combo_fill = f"background-color: {theme['surface']};"
            panel_line = theme["panel_line"]
            bar_edge = f"border: 3px double {panel_line}; border-radius: 10px;"
            bar_margin = "margin: 4px 6px;"
            window_bg = theme.get("window_base", theme["chrome_bottom"])
            divider_col = theme["muted"]
        else:
            chrome_fill = f"background: {chrome_bg};"
            emoji_fill = f"background-color: {theme['surface']};"
            combo_fill = f"background-color: {theme['surface']};"
            panel_line = theme["border"]
            bar_edge = "border: none;"
            bar_margin = ""
            window_bg = theme["chrome_bottom"]
            divider_col = theme["muted"]

        # Carded panels frame the emoji/glyph strips with their own double line,
        # so drop the strips' inner hairline there.
        strip_edge = "none" if theme.get("panel_cards") else f"1px solid {panel_line}"

        caret_path = caret_icon(theme["chrome_fg"])

        self.setStyleSheet(
            f"""
            QMainWindow {{ background-color: {window_bg}; }}
            QMainWindow::separator {{ background: {window_bg}; width: 4px; height: 4px; }}
            QMenuBar {{ background: transparent; color: {theme['chrome_fg']}; padding: 3px 6px; }}
            QMenuBar::item {{ background: transparent; padding: 5px 12px; border-radius: 6px; }}
            QMenuBar::item:selected {{ background: {theme['button_hover']}; }}
            QMenu {{ background-color: {theme['chrome_bottom']}; color: {theme['chrome_fg']}; border: 1px solid {panel_line}; border-radius: 8px; padding: 4px; }}
            QMenu::item {{ padding: 6px 20px; border-radius: 6px; }}
            QMenu::item:selected {{ background: {theme['accent']}; }}
            QMenu::separator {{ height: 1px; background: {panel_line}; margin: 4px 8px; }}
            QToolBar {{ {chrome_fill} {bar_edge} {bar_margin} padding: 6px 9px; spacing: 5px; }}
            QToolBar::separator {{ background: {panel_line}; width: 1px; margin: 5px 7px; }}
            QStatusBar {{ {chrome_fill} {bar_edge} {bar_margin} color: {theme['chrome_fg']}; padding: 4px 12px; }}
            QStatusBar::item {{ border: none; }}
            QStatusBar QLabel {{ background: transparent; color: {theme['chrome_fg']}; }}
            QLabel#countLabel {{ color: {theme['muted']}; padding-right: 8px; }}
            #emojiStrip {{ {emoji_fill} border: {strip_edge}; border-radius: 10px; }}
            #emojiFull {{ {emoji_fill} border: none; }}
            #emojiDivider {{ background: {divider_col}; margin: 8px 2px; border: none; }}
            #glyphStrip {{ {emoji_fill} border: {strip_edge}; border-radius: 10px; }}
            #glyphFull {{ {emoji_fill} border: none; }}
            #glyphFull QToolButton {{ color: {theme['glyph_fg']}; }}
            #glyphFull QToolButton:hover {{ color: {theme['glyph_fg_hover']}; background: {theme['button_hover']}; }}
            #glyphHandle {{ background: transparent; }}
            QToolButton#glyphChevron {{ border: none; background: transparent; border-radius: 6px; }}
            QToolButton#glyphChevron:hover {{ background: {theme['button_hover']}; }}
            QScrollArea {{ background: transparent; border: none; }}
            QToolButton {{ background: transparent; color: {theme['chrome_fg']}; border: none; border-radius: 8px; padding: 2px; }}
            QToolButton:hover {{ background: {theme['button_hover']}; }}
            QToolButton:checked {{ background: {theme['accent']}; }}
            QToolButton::menu-button {{ border: none; background: transparent; width: 13px; border-radius: 6px; }}
            QToolButton::menu-button:hover {{ background: {theme['button_hover']}; }}
            QToolButton::menu-arrow {{ image: url({caret_path}); width: 9px; height: 6px; }}
            QToolButton#moonButton {{ border: 1px solid {panel_line}; border-radius: 19px; background: {theme['button_hover']}; }}
            QToolButton#moonButton:hover {{ background: {theme['accent']}; }}
            QComboBox {{ {combo_fill} color: {theme['chrome_fg']}; border: 1px solid {panel_line}; border-radius: 8px; padding: 4px 8px; }}
            QComboBox:hover {{ border: 1px solid {theme['accent']}; }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox::down-arrow {{ image: url({caret_path}); width: 11px; height: 7px; }}
            QComboBox QAbstractItemView {{ background-color: {theme['chrome_bottom']}; color: {theme['chrome_fg']}; border: 1px solid {panel_line}; border-radius: 8px; padding: 4px; selection-background-color: {theme['accent']}; }}
            QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; border-radius: 4px; }}
            QScrollBar::handle:vertical {{ background: {theme['scrollbar']}; border-radius: 4px; min-height: 32px; }}
            QScrollBar::handle:vertical:hover {{ background: {theme['scrollbar_hover']}; }}
            QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; border-radius: 4px; }}
            QScrollBar::handle:horizontal {{ background: {theme['scrollbar']}; border-radius: 4px; min-width: 32px; }}
            QScrollBar::handle:horizontal:hover {{ background: {theme['scrollbar_hover']}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
            QTabWidget::pane {{ border: none; }}
            QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
            QTabBar::tab {{ background: {theme['surface']}; color: {theme['muted']}; border: 1px solid {panel_line}; border-bottom: none; border-top-left-radius: 8px; border-top-right-radius: 8px; padding: 5px 14px; margin: 3px 2px 0 0; }}
            QTabBar::tab:selected {{ background: {theme['button_hover']}; color: {theme['chrome_fg']}; }}
            QTabBar::tab:hover {{ background: {theme['button_hover']}; }}
            QToolButton#tabClose {{ border: none; background: transparent; border-radius: 5px; margin-left: 2px; }}
            QToolButton#tabClose:hover {{ background: {theme['button_hover']}; }}
            QFrame#updateBar {{ background: {theme['surface']}; border: 1px solid {theme['accent']}; border-radius: 8px; margin: 3px 5px 5px 5px; }}
            QLabel#updateText {{ background: transparent; color: {theme['chrome_fg']}; }}
            QPushButton#updateDownload {{ background: {theme['accent']}; color: #ffffff; border: none; border-radius: 6px; padding: 5px 16px; }}
            QPushButton#updateDownload:hover {{ background: {theme['sel_bg']}; }}
            QPushButton#updateDismiss {{ background: transparent; color: {theme['muted']}; border: none; border-radius: 6px; padding: 5px 12px; }}
            QPushButton#updateDismiss:hover {{ background: {theme['button_hover']}; color: {theme['chrome_fg']}; }}
            """
        )

        self._apply_editor_appearance(theme)
        self._refresh_icons(theme["chrome_fg"])
        if hasattr(self, "_tab_strip"):
            # A divider under the tab strip, in the theme's panel-line colour.
            self._tab_strip.setStyleSheet(
                "#tabStrip { background: transparent;"
                f" border-bottom: 1px solid {panel_line}; }}"
            )
            self._rebuild_tabs()  # restyle chips + close icons for the new theme
        self._refresh_glyph_chevron()
        if hasattr(self, "text_color_btn"):
            self._refresh_color_button(self.text_color_btn)
            self._refresh_color_button(self.highlight_btn)
        if hasattr(self, "font_box"):
            self.font_box.refresh_theme()
        self._refresh_column_borders(theme["glyph_fg"])

        # Keep the toolbar dropdown and Format-menu radio in sync with the choice.
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentText(name)
        self.theme_combo.blockSignals(False)
        if hasattr(self, "theme_actions"):
            self.theme_actions[name].setChecked(True)

        self._settings.setValue("theme", name)

        # The painted starfield backdrop (if any) is size-specific; drop the
        # cache and repaint so the new theme's backdrop shows immediately.
        self._bg_size = None
        self.update()

    # ---- Update notice -----------------------------------------------------
    def _make_update_bar(self):
        """Build the hidden 'update available' strip shown under the toolbars."""
        bar = QFrame()
        bar.setObjectName("updateBar")
        bar.hide()  # only revealed if a newer release is found
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(10)

        self._update_label = QLabel("A new version of MoonScribe is available.")
        self._update_label.setObjectName("updateText")

        download = QPushButton("Download")
        download.setObjectName("updateDownload")
        download.setCursor(Qt.CursorShape.PointingHandCursor)
        download.clicked.connect(self._open_releases_page)

        dismiss = QPushButton("Dismiss")
        dismiss.setObjectName("updateDismiss")
        dismiss.setCursor(Qt.CursorShape.PointingHandCursor)
        dismiss.clicked.connect(self._dismiss_update)

        layout.addWidget(self._update_label)
        layout.addStretch(1)
        layout.addWidget(download)
        layout.addWidget(dismiss)
        return bar

    def _check_for_update(self):
        """Ask GitHub for the latest release, off the main thread's critical path.

        Everything here is wrapped so a failure (offline, DNS, TLS, bad JSON)
        stays completely invisible — the app carries on as if nothing happened.
        """
        try:
            self._net = QNetworkAccessManager(self)
            request = QNetworkRequest(QUrl(LATEST_RELEASE_API))
            # GitHub's API requires a User-Agent; Accept pins the API version.
            request.setHeader(
                QNetworkRequest.KnownHeaders.UserAgentHeader,
                f"MoonScribe/{APP_VERSION}",
            )
            request.setRawHeader(b"Accept", b"application/vnd.github+json")
            reply = self._net.get(request)
            reply.finished.connect(lambda: self._on_update_reply(reply))
        except Exception:
            pass  # never let the update check disturb the app

    def _on_update_reply(self, reply):
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                return
            raw = bytes(reply.readAll()).decode("utf-8", "replace")
            tag = str(json.loads(raw).get("tag_name", "")).strip()
            latest = parse_version(tag)
            current = parse_version(APP_VERSION)
            if latest is None or current is None or latest <= current:
                return  # up to date, or the tag was unreadable — say nothing
            dismissed = self._settings.value("updates/dismissed_version", "") or ""
            if tag == dismissed:
                return  # the user already waved this exact version away
            self._latest_tag = tag
            self._update_label.setText(
                f"🌙  MoonScribe {tag.lstrip('vV')} is available "
                f"— you have {APP_VERSION}."
            )
            self._update_bar.show()
        except Exception:
            pass  # any parsing hiccup: stay quiet
        finally:
            reply.deleteLater()

    def _open_releases_page(self):
        # Opens the releases page in the user's browser; the app never downloads
        # or installs anything itself — the person stays fully in control.
        QDesktopServices.openUrl(QUrl(RELEASES_PAGE))

    def _dismiss_update(self):
        # Remember this version so it won't nag again; a newer one still will.
        tag = getattr(self, "_latest_tag", "")
        if tag:
            self._settings.setValue("updates/dismissed_version", tag)
        self._update_bar.hide()

    # ---- File actions ------------------------------------------------------
    def file_new(self):
        # A new note simply opens a fresh tab — nothing is discarded.
        self._add_tab()
        self._update_title()

    def file_open(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open", "", OPEN_FILTER)
        if path:
            self._open_note_path(path)

    def _open_note_path(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except OSError as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not open file:\n{error}")
            return

        # Reuse a blank current tab, otherwise open the file in its own tab.
        editor = self._target_editor_for_open()

        lower = path.lower()
        if lower.endswith((NATIVE_EXT, ".html", ".htm")):
            # Drop any baked-in theme block so the editor follows the live theme,
            # not the background stored when the note was last saved/exported.
            editor.setHtml(_THEME_BLOCK_RE.sub("\n", content))
        else:
            editor.setPlainText(content)

        if lower.endswith(NATIVE_EXT):
            # A native note: Save writes straight back to it.
            editor._path = path
            editor._suggested = None
        else:
            # An imported HTML/TXT file: treat it as a fresh note so Save routes
            # to Save As and writes a proper .mnote instead of overwriting it.
            editor._path = None
            editor._suggested = os.path.splitext(os.path.basename(path))[0]
        editor.document().setModified(False)
        self._update_title()

    def _tab_name(self, editor):
        if editor._path:
            return os.path.basename(editor._path)
        if editor._suggested:
            return editor._suggested
        return "Untitled"

    def save_notebook(self):
        """Save the open tabs back to the current notebook file.

        If this session isn't tied to a notebook yet (none opened or saved this
        run), fall back to asking for a name — but once it has one, saving writes
        straight back to the same file without re-asking every time.
        """
        path = self._notebook_path
        if not path or not os.path.isdir(os.path.dirname(path) or "."):
            self.save_notebook_as()
            return
        self._write_notebook(path)

    def save_notebook_as(self):
        """Save every open tab as one portable .mnotebook file, choosing where."""
        start = self._notebook_path or ("notebook" + NOTEBOOK_EXT)
        path, _ = QFileDialog.getSaveFileName(
            self, "Save Notebook", start, NOTEBOOK_FILTER
        )
        if not path:
            return
        if not path.lower().endswith(NOTEBOOK_EXT):
            path += NOTEBOOK_EXT
        self._write_notebook(path)

    def _write_notebook(self, path):
        """Write every open tab into the .mnotebook at ``path`` and remember it."""
        data = {
            "moonscribe_notebook": 1,
            "active": self.tabs.currentIndex(),
            "tabs": [
                {
                    "name": self._tab_name(editor),
                    "path": editor._path,
                    "html": editor.toHtml(),
                }
                for editor in self._all_editors()
            ],
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except OSError as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not save notebook:\n{error}")
            return
        self._notebook_path = path  # remember it for next time
        # The tabs are now saved (inside the notebook), so clear their unsaved
        # marks — closing shouldn't nag to save each one individually.
        for editor in self._all_editors():
            editor.document().setModified(False)
            self._update_tab_label(editor)
        self._update_title()
        self.statusBar().showMessage(
            f"Notebook saved — {os.path.basename(path)}", 4000
        )

    def open_notebook(self):
        """Open a .mnotebook, restoring all its tabs at once (on request only)."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Notebook", "", NOTEBOOK_FILTER
        )
        if path:
            self._open_notebook_path(path)

    def open_file_at(self, path):
        """Open a note or notebook by path (used when launched with a file)."""
        if path.lower().endswith(NOTEBOOK_EXT):
            self._open_notebook_path(path)
        else:
            self._open_note_path(path)

    def _open_notebook_path(self, path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not open notebook:\n{error}")
            return
        tabs = data.get("tabs") if isinstance(data, dict) else None
        if not isinstance(data, dict) or "moonscribe_notebook" not in data or not tabs:
            QMessageBox.warning(
                self, "MoonScribe", "That doesn't look like a MoonScribe notebook."
            )
            return

        # Reuse a lone pristine blank tab for the first note; otherwise add tabs.
        pristine = None
        if self.tabs.count() == 1:
            only = self.tabs.widget(0)
            if (only._path is None and not only.document().isModified()
                    and not only.toPlainText().strip()):
                pristine = only
        base = 0 if pristine is not None else self.tabs.count()

        for i, entry in enumerate(tabs):
            editor = pristine if (i == 0 and pristine is not None) else self._add_tab(make_current=False)
            editor.setHtml(entry.get("html", ""))
            saved_path = entry.get("path")
            if saved_path:
                editor._path = saved_path
                editor._suggested = None
            else:
                editor._path = None
                editor._suggested = entry.get("name") or None
            editor.document().setModified(False)
            self._update_tab_label(editor)

        active = data.get("active", 0)
        if not isinstance(active, int) or not (0 <= active < len(tabs)):
            active = 0
        self.tabs.setCurrentIndex(base + active)
        self._notebook_path = path  # saving now writes back here, no re-prompt
        self._update_tabbar_visibility()
        self._update_title()
        if self.editor is not None:
            self.editor.setFocus()

    def file_save(self):
        if self.current_path is None:
            return self.file_save_as()
        return self._write_to(self.current_path)

    def file_save_as(self):
        default = self._base_name() + NATIVE_EXT
        path, _ = QFileDialog.getSaveFileName(self, "Save As", default, SAVE_FILTER)
        if not path:
            return False
        if not path.lower().endswith(NATIVE_EXT):
            path += NATIVE_EXT
        return self._write_to(path)

    def _write_to(self, path):
        # Native .mnote: store the editor's own rich-text HTML verbatim, so
        # reopening in MoonScribe restores the note exactly, fully editable.
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.editor.toHtml())
        except OSError as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not save file:\n{error}")
            return False

        self.current_path = path
        self._suggested_name = None
        self.editor.document().setModified(False)
        self._clear_recovery()  # the file on disk is now the source of truth
        self._update_title()
        return True

    # ---- Exports (one-way; never touch current_path or the modified flag) --
    def _base_name(self):
        """Best filename stem for Save As / Export dialogs."""
        if self.current_path:
            return os.path.splitext(os.path.basename(self.current_path))[0]
        return self._suggested_name or "untitled"

    def export_html(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export as Offline HTML", self._base_name() + ".html",
            "Web Page (*.html *.htm)",
        )
        if not path:
            return
        if not path.lower().endswith((".html", ".htm")):
            path += ".html"
        self._export_write(path, self._themed_html())

    def export_txt(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export as Plain Text", self._base_name() + ".txt", "Text File (*.txt)",
        )
        if not path:
            return
        if not path.lower().endswith(".txt"):
            path += ".txt"
        self._export_write(path, self.editor.toPlainText())

    def _export_write(self, path, content):
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        except OSError as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not export file:\n{error}")

    def export_pdf(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export as PDF", self._base_name() + ".pdf", "PDF Document (*.pdf)",
        )
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            self._render_themed_pdf(path)
        except OSError as error:
            QMessageBox.warning(self, "MoonScribe", f"Could not export PDF:\n{error}")

    def _render_themed_pdf(self, path):
        """Paint each page with the active theme's background (nebula for Cosmic,
        solid fill otherwise) and lay the text over it in the theme's own colour,
        so the PDF looks like the note did in the app."""
        theme = THEMES[self._current_theme]
        writer = QPdfWriter(path)
        writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
        writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
        writer.setResolution(150)

        full = writer.pageLayout().fullRectPixels(writer.resolution())
        page_w, page_h = full.width(), full.height()
        inset = round(page_w * 0.08)
        text_w, text_h = page_w - 2 * inset, page_h - 2 * inset

        # Rebuild the document with the theme's text colour as the default, so
        # writing left at the app's default colour prints legibly on the themed
        # page; text the user explicitly coloured keeps its own colour.
        doc = QTextDocument()
        doc.setDefaultFont(self._base_font)
        doc.setDefaultStyleSheet(f"body {{ color: {theme['editor_fg']}; }}")
        doc.setHtml(self.editor.toHtml())
        doc.setPageSize(QSizeF(text_w, text_h))

        cosmic_bg = self._paint_cosmic_scene(page_w, page_h) if theme["cosmic"] else None

        painter = QPainter(writer)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        try:
            for i in range(max(1, doc.pageCount())):
                if i:
                    writer.newPage()
                if cosmic_bg is not None:
                    painter.drawPixmap(0, 0, cosmic_bg)
                else:
                    painter.fillRect(QRectF(0, 0, page_w, page_h), QColor(theme["editor_bg"]))
                painter.save()
                painter.setClipRect(QRectF(inset, inset, text_w, text_h))
                painter.translate(inset, inset - i * text_h)
                doc.drawContents(painter, QRectF(0, i * text_h, text_w, text_h))
                painter.restore()
        finally:
            painter.end()

    # ---- Autosave / recovery ----------------------------------------------
    def _autosave(self):
        """Every 60s, mirror unsaved edits to a recovery file so a crash or
        power loss doesn't lose work.  Skips when there's nothing to protect."""
        if not self.editor.document().isModified():
            return
        if not self.editor.toPlainText().strip():
            return
        try:
            os.makedirs(os.path.dirname(self._recovery_path), exist_ok=True)
            with open(self._recovery_path, "w", encoding="utf-8") as f:
                f.write(self.editor.toHtml())
        except OSError:
            return  # a failed autosave shouldn't interrupt writing
        self._settings.setValue("recovery/active", True)
        self._settings.setValue("recovery/original", self.current_path or "")

    def _clear_recovery(self):
        """Drop the recovery copy — called after a real save, New, or clean exit."""
        self._settings.remove("recovery/active")
        self._settings.remove("recovery/original")
        try:
            if os.path.exists(self._recovery_path):
                os.remove(self._recovery_path)
        except OSError:
            pass

    def _maybe_recover(self):
        """On startup, offer to restore a recovery file left by a previous run."""
        if not self._settings.value("recovery/active", False, type=bool):
            return
        if not os.path.exists(self._recovery_path):
            self._clear_recovery()
            return
        choice = QMessageBox.question(
            self,
            "MoonScribe",
            "MoonScribe found unsaved work from your last session.\n"
            "Restore previous session?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            self._clear_recovery()
            return
        try:
            with open(self._recovery_path, "r", encoding="utf-8") as f:
                html = f.read()
        except OSError:
            self._clear_recovery()
            return
        self.editor.setHtml(_THEME_BLOCK_RE.sub("\n", html))
        original = self._settings.value("recovery/original", "") or ""
        self.current_path = original or None
        self.editor.document().setModified(True)  # still unsaved until they save
        self._update_title()

    def _cosmic_art_b64(self):
        """Base64 of the nebula PNG, cached, so cosmic notes stay self-contained."""
        if getattr(self, "_cosmic_b64", None) is None:
            try:
                with open(COSMIC_ART, "rb") as f:
                    self._cosmic_b64 = base64.b64encode(f.read()).decode("ascii")
            except OSError:
                self._cosmic_b64 = ""
        return self._cosmic_b64

    def _themed_html(self):
        """The document's HTML with the current theme's background, text color,
        and padding baked in, so double-clicking the saved .html opens (in a
        browser) looking like it did in the app.  The injected rules are wrapped
        in THEME_MARK_* so file_open() can strip them on the way back in."""
        html = self.editor.toHtml()
        theme = THEMES[self._current_theme]

        if theme["cosmic"]:
            art = self._cosmic_art_b64()
            base = "#0a0c1e"
            if art:
                background = (
                    "  background-color: #0a0c1e;\n"
                    "  background-image:\n"
                    "    linear-gradient(rgba(8,10,24,0.30), rgba(8,10,24,0.30)),\n"
                    "    radial-gradient(circle at 80% 74%, rgba(8,10,24,0) 28%, rgba(6,8,20,0.9) 78%),\n"
                    f'    url("data:image/png;base64,{art}");\n'
                    "  background-position: center, center, bottom right;\n"
                    "  background-size: cover, cover, cover;\n"
                    "  background-repeat: no-repeat;\n"
                    "  background-attachment: fixed;\n"
                )
            else:
                background = f"  background-color: {theme['editor_bg']};\n"
        else:
            base = theme["editor_bg"]
            background = f"  background-color: {theme['editor_bg']};\n"

        block = (
            f"\n{THEME_MARK_START}\n"
            f"html {{ background-color: {base}; }}\n"
            "body {\n"
            f"  color: {theme['editor_fg']};\n"
            "  margin: 0; padding: 40px; min-height: 100vh; box-sizing: border-box;\n"
            f"{background}"
            "}\n"
            f"{THEME_MARK_END}\n"
        )

        if "</style>" in html:
            return html.replace("</style>", block + "</style>", 1)
        return html.replace("<head>", "<head><style>" + block + "</style>", 1)

    # ---- Unsaved-changes handling -----------------------------------------
    def closeEvent(self, event):
        # Warn per unsaved tab; any Cancel aborts the whole close.
        for editor in self._all_editors():
            if editor.document().isModified():
                self.tabs.setCurrentWidget(editor)
                if not self._confirm_close_editor(editor):
                    event.ignore()
                    return
        self._clear_recovery()  # clean exit — no crash recovery needed
        event.accept()

    # ---- Title -------------------------------------------------------------
    def _update_title(self):
        e = self.editor
        name = e._path if (e is not None and e._path) else "Untitled"
        marker = "*" if (e is not None and e.document().isModified()) else ""
        self.setWindowTitle(f"{marker}{name} — MoonScribe")
        if e is not None:
            self._update_tab_label(e)


def register_file_associations():
    """Associate .mnote/.mnotebook with this MoonScribe.exe (per-user, no admin).

    Runs only from the frozen exe, so the command points at MoonScribe.exe (not
    python), and re-registers each launch — which also keeps the path correct if
    the portable app is moved. Writes only under HKCU\\Software\\Classes (a
    per-user setting, reversible). Fully best-effort: never breaks startup.
    """
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        import winreg

        exe = sys.executable
        classes = r"Software\Classes"
        assocs = [
            (".mnote", "MoonScribe.note", "MoonScribe Note"),
            (".mnotebook", "MoonScribe.notebook", "MoonScribe Notebook"),
        ]
        for ext, progid, desc in assocs:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{classes}\\{ext}") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, progid)
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"{classes}\\{progid}") as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, desc)
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER, f"{classes}\\{progid}\\DefaultIcon"
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f'"{exe}",0')
            with winreg.CreateKey(
                winreg.HKEY_CURRENT_USER, f"{classes}\\{progid}\\shell\\open\\command"
            ) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, f'"{exe}" "%1"')
        # Nudge Explorer to notice the new associations/icons.
        try:
            import ctypes

            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
        except Exception:
            pass
    except Exception:
        pass  # never let association setup interfere with launching


def main():
    # Silence harmless "CreateFontFaceFromHDC failed" chatter that Qt prints when
    # it enumerates a few legacy Windows bitmap fonts for the font picker.
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts=false")

    # Tell Windows we're our own app (not "python"), so the taskbar groups the
    # window under the MoonScribe icon instead of the generic Python one.
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MoonScribe.App")
        except Exception:
            pass

    register_file_associations()

    app = QApplication(sys.argv)
    app.setOrganizationName("MoonScribe")
    app.setApplicationName("MoonScribe")
    app.setWindowIcon(QIcon(ICON_PNG))
    register_logo_font()
    window = MoonScribe()
    window.show()
    # If launched with a file (e.g. double-clicking a .mnote or .mnotebook once
    # Windows is set to open them with MoonScribe), open it now.
    for candidate in sys.argv[1:]:
        if os.path.isfile(candidate):
            window.open_file_at(candidate)
            break
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
