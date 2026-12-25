"""Fondations visuelles de l'atelier. Aucune police ni image chargée à distance."""

from functools import lru_cache
from pathlib import Path
from string import Template

from PyQt6.QtCore import QDir, QPointF
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QIcon,
    QPainter,
    QPalette,
    QPixmap,
    QRadialGradient,
)

ROOT = Path(__file__).parent
ASSETS = ROOT / "assets"
COLORS = {
    "base": "#0a101a",
    "surface": "#1b2533",
    "input": "#101823",
    "ink": "#edf4f2",
    "muted": "#a0b2b1",
    "dim": "#798f8f",
    "accent": "#66b6ff",
    "light": "#9cceff",
    "on_accent": "#081522",
    "selected": "#172b40",
    "focus": "#345e85",
    "live": "#7ee6aa",
    "warning": "#e7c586",
    "danger": "#ffab9e",
    "end": "#e95059",
    "glass": "rgba(255,255,255,12)",
    "hover": "rgba(255,255,255,21)",
    "border": "rgba(255,255,255,35)",
    "hairline": "rgba(255,255,255,17)",
}


def color(role):
    return QColor(COLORS[role])


def palette():
    result = QPalette()
    for role, name in {
        "Window": "base",
        "WindowText": "ink",
        "Text": "ink",
        "ButtonText": "ink",
        "Base": "input",
        "AlternateBase": "surface",
        "Button": "surface",
        "ToolTipBase": "surface",
        "ToolTipText": "ink",
        "Highlight": "focus",
        "HighlightedText": "ink",
        "PlaceholderText": "dim",
        "Link": "accent",
    }.items():
        result.setColor(getattr(QPalette.ColorRole, role), color(name))
    for role in ["Text", "WindowText", "ButtonText"]:
        result.setColor(
            QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), color("dim")
        )
    return result


@lru_cache(maxsize=1)
def fonts():
    families = []
    for name in ("dm-sans", "manrope"):
        # Les instances statiques restent lisibles sur les Qt sans axe variable wght.
        names = []
        for source in sorted((ASSETS / "fonts" / name).glob("*.woff2")):
            idx = QFontDatabase.addApplicationFont(str(source))
            names.extend(QFontDatabase.applicationFontFamilies(idx))
        families.append(names[0] if names else "Sans Serif")
    return families


def font(size, weight=400, title=False):
    result = QFont(fonts()[int(title)])
    result.setPixelSize(size)
    result.setWeight(QFont.Weight(weight))
    return result


def apply_theme(window, performance=False):
    QDir.setSearchPaths("symbols", [str(ASSETS / "icons")])
    body, title = fonts()
    tokens = dict(COLORS, body=body, title=title)
    if performance:
        tokens.update(glass="#161f2b", hover="#24303e", border="#37414d", hairline="#26303c")
    style = Template((ROOT / "atelier.qss").read_text(encoding="utf-8"))
    window.setPalette(palette())
    window.setStyleSheet(style.substitute(tokens))
    window.update()


def background(widget, performance):
    p = QPainter(widget)
    p.fillRect(widget.rect(), color("base"))
    if not performance:
        p.scale(widget.width(), widget.height())
        for x, y, radius, rgb, alpha in (
            (0.12, 0.05, 0.58, "#224c73", 61),
            (0.90, 0.75, 0.55, "#4c3a70", 51),
        ):
            gradient = QRadialGradient(QPointF(x, y), radius)
            c = QColor(rgb)
            c.setAlpha(alpha)
            gradient.setColorAt(0, c)
            c.setAlpha(0)
            gradient.setColorAt(1, c)
            p.fillRect(0, 0, 1, 1, gradient)
    p.end()


# Petits pictogrammes spécifiques à la fenêtre et au montage.
PATHS = {
    "more": "M5 11a1 1 0 1 1 0 2a1 1 0 1 1 0-2m7 0a1 1 0 1 1 0 2a1 1 0 1 1 0-2m7 0a1 1 0 1 1 0 2a1 1 0 1 1 0-2",
    "video": "M5 5h14q2 0 2 2v10q0 2-2 2H5q-2 0-2-2V7q0-2 2-2z M10 9l5 3-5 3z",
    "captions": "M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2z M6 11h2m4 0h6M6 15h6m4 0h2",
    "play": "M6 5q0-2 2-1l12 7q1.6 1 0 2L8 20q-2 1-2-1z",
    "stop": "M6 5h12q1 0 1 1v12q0 1-1 1H6q-1 0-1-1V6q0-1 1-1z",
    "folder": "M3 7q0-2 2-2h5l2 2h7q2 0 2 2v8q0 2-2 2H5q-2 0-2-2zM3 10h18",
    "journal": "M6 3h12q1 0 1 1v16q0 1-1 1H6q-1 0-1-1V4q0-1 1-1z M9 8h6m-6 4h6m-6 4h3",
    "max": "M6 5h12q1 0 1 1v12q0 1-1 1H6q-1 0-1-1V6q0-1 1-1z",
    "restore": "M8 5h11v11M5 8h11v11H5z",
    "copy": "M8 4h12v12M4 8h12v12H4z",
    "headphones": "M3 15v-3a9 9 0 0 1 18 0v3M3 13h3q2 0 2 2v3q0 2-2 2H5q-2 0-2-2zM21 13h-3q-2 0-2 2v3q0 2 2 2h1q2 0 2-2z",
}


@lru_cache(maxsize=128)
def icon(name, role="ink"):
    if name in PATHS:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
            'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" '
            f'stroke-linejoin="round"><path d="{PATHS[name]}"/></svg>'
        )
    else:
        svg = (ASSETS / "icons" / f"{name}.svg").read_text(encoding="utf-8")
    result = QIcon()
    for mode, tone in [(QIcon.Mode.Normal, role), (QIcon.Mode.Disabled, "dim")]:
        data = svg.replace("currentColor", COLORS[tone]).replace('="24"', '="72"')
        pix = QPixmap()
        if pix.loadFromData(data.encode(), "SVG"):
            pix.setDevicePixelRatio(3)
            result.addPixmap(pix, mode)
    return result


def style_property(widget, key, value):
    if widget.property(key) != value:
        widget.setProperty(key, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()
