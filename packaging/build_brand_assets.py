"""Regenerate the committed vector-derived logo assets (requires Pillow)."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1] / "foamstudio" / "assets"
GREEN, ORANGE = "#3D8050", "#B95D21"
LIGHT_GREEN, LIGHT_ORANGE = "#82BD91", "#EDA56B"


def build():
    ROOT.mkdir(exist_ok=True)
    # The same geometry is used for the SVG, app mark and Windows icon.
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 96" role="img" aria-label="FoamLSN">\n'
    mark = '<g fill="none" stroke-linecap="round" stroke-linejoin="round">'
    mark += f'<path d="M48 5 86 27V69L48 91 10 69V27Z" stroke="{LIGHT_GREEN}" stroke-width="5"/>'
    mark += f'<path d="M25 35H47C57 35 59 25 71 25M25 49H57C65 49 66 39 75 39M25 63H43C55 63 57 73 69 73" stroke="{LIGHT_GREEN}" stroke-width="5"/>'
    mark += f'<circle cx="65" cy="58" r="8" fill="{LIGHT_ORANGE}" stroke="none"/><circle cx="31" cy="76" r="4" fill="{LIGHT_ORANGE}" stroke="none"/></g>'
    (ROOT / "logo.svg").write_text(svg + mark + f'<text x="106" y="64" font-family="Segoe UI,Arial,sans-serif" font-size="49" font-weight="700" fill="{LIGHT_GREEN}">Foam<tspan fill="{LIGHT_ORANGE}">LSN</tspan></text></svg>\n', encoding="utf-8")
    (ROOT / "mark.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96">' + mark + '</svg>\n', encoding="utf-8")
    scale = 8
    image = Image.new("RGBA", (96*scale, 96*scale))
    draw = ImageDraw.Draw(image)
    def line(points, color, width):
        points = [(round(x*scale), round(y*scale)) for x, y in points]
        draw.line(points, fill=color, width=width*scale, joint="curve")
        r = width*scale/2
        for x, y in points:
            draw.ellipse((x-r, y-r, x+r, y+r), fill=color)
    line([(48,5),(86,27),(86,69),(48,91),(10,69),(10,27),(48,5)], LIGHT_GREEN, 5)
    line([(25,35),(47,35),(53,33),(60,28),(65,26),(71,25)], LIGHT_GREEN, 5)
    line([(25,49),(57,49),(63,47),(69,41),(75,39)], LIGHT_GREEN, 5)
    line([(25,63),(43,63),(49,65),(57,70),(63,72),(69,73)], LIGHT_GREEN, 5)
    for x, y, r in ((65,58,8),(31,76,4)):
        draw.ellipse(((x-r)*scale,(y-r)*scale,(x+r)*scale,(y+r)*scale), fill=LIGHT_ORANGE)
    image.resize((64,64), Image.Resampling.LANCZOS).save(ROOT / "mark.png")
    image.save(ROOT / "icon.ico", sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])


if __name__ == "__main__":
    build()
