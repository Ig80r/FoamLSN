"""Mode-specific Qt chrome. Scientific color maps belong to the renderers."""
from functools import lru_cache
from pathlib import Path
from string import Template

from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

HERE = Path(__file__).resolve().parent
ICONS = HERE / "assets/icons"
PALETTES = {
    "cfd": dict(
        base="#0C100F",
        panel="#111715",
        field="#0F1413",
        border="#202926",
        accent="#34B57E",
        hover="#3EC88D",
        ink="#08130E",
        active="#1A2923",
        highlight="#6CE0AB",
        thumb="#293632",
        secondary="#18211E",
        muted="#8A9994",
        disabled="#64726C",
        text="#EBF0EE",
        subtle="#A8B6B0",
    ),
    "cfd_dem": dict(
        base="#100E0C",
        panel="#161310",
        field="#12100D",
        border="#2B251F",
        accent="#D9943A",
        hover="#E5A652",
        ink="#140D04",
        active="#2B2115",
        highlight="#F0BD72",
        thumb="#3B3228",
        secondary="#211C16",
        muted="#A99B8A",
        disabled="#786C5F",
        text="#F3EEE8",
        subtle="#C4B6A4",
    ),
}


LIGHT = {
    "cfd": dict(
        base="#D7E0DD",
        panel="#E0E8E5",
        field="#EBF0EE",
        border="#A6B7B0",
        active="#BBDACD",
        highlight="#10563F",
        thumb="#8EA79D",
        secondary="#D0DCD7",
        muted="#344B42",
        disabled="#52645B",
        text="#192D26",
        subtle="#233C32",
    ),
    "cfd_dem": dict(
        base="#E0DAD2",
        panel="#E9E3DA",
        field="#F1EDE6",
        border="#BDAF9D",
        active="#E7CDA9",
        highlight="#734106",
        thumb="#AE9D87",
        secondary="#DAD1C4",
        muted="#4C3F31",
        disabled="#655747",
        text="#31271B",
        subtle="#46351E",
    ),
}


def palette(mode, dark):
    return PALETTES[mode] if dark else PALETTES[mode] | LIGHT[mode]


@lru_cache(maxsize=4)
def stylesheet(mode, dark):
    template = Template((HERE / "theme.qss").read_text(encoding="utf-8-sig"))
    return template.substitute(icons=ICONS.as_posix(), **palette(mode, dark))


def svg_icon(path, colors, size):
    svg = path.read_text(encoding="utf-8-sig")
    for source, target in colors.items():
        svg = svg.replace(source, target)
    icon = QIcon()
    for scale in (1, 2, 3):
        px = size * scale
        data = (
            svg.replace("<svg ", f'<svg width="{px}" height="{px}" ', 1)
            if 'width="24"' not in svg
            else svg.replace('width="24" height="24"', f'width="{px}" height="{px}"')
        )
        pix = QPixmap()
        if not pix.loadFromData(data.encode(), "SVG"):
            raise ValueError(f"SVG inválido em {path}")
        pix.setDevicePixelRatio(scale)
        icon.addPixmap(pix)
    return icon


def apply_theme(window, mode):
    dark = window.s.dark
    tokens = palette(mode, dark)
    QApplication.instance().setStyleSheet(stylesheet(mode, dark))
    mark = svg_icon(
        HERE.parent / "foamstudio/assets/mark.svg",
        {"#82BD91": tokens["accent"], "#EDA56B": tokens["highlight"]},
        32,
    )
    window.setWindowIcon(mark)
    window.logo.setPixmap(mark.pixmap(30, 30))
    for b in window.rail_buttons.values():
        path = ICONS / (b.icon_name + ".svg")
        icon = QIcon()
        normal = svg_icon(path, {"#8A9994": tokens["muted"]}, 16)
        active = svg_icon(path, {"#8A9994": tokens["highlight"]}, 16)
        for scale in (1, 2, 3):
            off = normal.pixmap(16 * scale, 16 * scale)
            off.setDevicePixelRatio(scale)
            icon.addPixmap(off, QIcon.Normal, QIcon.Off)
            pix = active.pixmap(16 * scale, 16 * scale)
            pix.setDevicePixelRatio(scale)
            for state in (QIcon.Normal, QIcon.Active):
                icon.addPixmap(pix, state, QIcon.On)
        b.setIcon(icon)
    window.toggle.setIcon(svg_icon(ICONS / "terminal.svg", {"#8A9994": tokens["highlight"]}, 16))
    window.theme = mode
    window.theme_button.setText("Claro" if dark else "Escuro")
    window.theme_button.setIcon(
        svg_icon(ICONS / ("sun.svg" if dark else "moon.svg"), {"#8A9994": tokens["text"]}, 16)
    )
    window.dark = dark
