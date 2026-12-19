"""Retained drawing primitives shared by the Qt painter, picking and PNG export."""
from itertools import count
from PySide6.QtCore import QPointF, Qt, QRectF
from PySide6.QtGui import QFont, QFontMetricsF, QImage, QPolygonF, QWindow
from .model import Widget


class PhotoImage:
    def __init__(self, master=None, data=None, format=None, file=None):
        self.image = QImage(str(file)) if file else QImage.fromData(data)
        if self.image.isNull():
            raise ValueError("Não foi possível decodificar a imagem.")

    def write(self, path, format="png"):
        if not self.image.save(str(path), format.upper()):
            raise OSError(f"Não foi possível salvar {path}.")

    def subsample(self, factor, vertical=None):
        return self.image.scaledToWidth(self.image.width() // factor)


def numbers(seq):
    for x in seq:
        if isinstance(x, (tuple, list)):
            yield from numbers(x)
        else:
            yield x


class Canvas(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.primitives = {}
        self._ids = count(1)
        self.revision = 0

    def _create(self, kind, points, style):
        key = next(self._ids)
        tags = style.pop("tags", ())
        style["tags"] = {tags} if isinstance(tags, str) else set(tags)
        if isinstance(style.get("arrowshape"), tuple):
            style["arrowshape"] = " ".join(map(str, style["arrowshape"]))
        self.primitives[key] = (kind, tuple(numbers(points)), style)
        self.revision += 1
        return key

    def create_text(self, *p, **kw):
        return self._create("text", p, kw)

    def create_planar_edges(self, edges, origin, scale, color):
        from PySide6.QtGui import QPainterPath

        if getattr(self, "_source_edges", None) is not edges:
            self._source_edges = edges
            path = QPainterPath()
            for a, b in edges:
                path.moveTo(*a[:2])
                path.lineTo(*b[:2])
            self._edge_path = path
        return self._create("edges", origin, dict(path=self._edge_path, scale=scale, fill=color))

    def create_line(self, *p, **kw):
        return self._create("line", p, kw)

    def create_oval(self, *p, **kw):
        return self._create("oval", p, kw)

    def create_polygon(self, *p, **kw):
        return self._create("polygon", p, kw)

    def create_rectangle(self, *p, **kw):
        return self._create("rectangle", p, kw)

    def create_image(self, *p, **kw):
        return self._create("image", p, kw)

    def type(self, key):
        return self.primitives[key][0]

    def coords(self, key):
        return self.primitives[key][1]

    def gettags(self, key):
        return self.primitives[key][2]["tags"]

    def itemcget(self, key, name):
        return self.primitives[key][2].get(name, {"width": 1, "arrowshape": "8 10 3"}.get(name, ""))

    def find_all(self):
        return self.primitives.keys()

    def matching(self, tag):
        if tag == "all":
            return tuple(self.primitives)
        if isinstance(tag, int):
            return (tag,) if tag in self.primitives else ()
        return [i for i in self.primitives if tag in self.gettags(i)]

    def itemconfigure(self, tag, **kw):
        for i in self.matching(tag):
            self.primitives[i][2].update(kw)
        self.revision += 1

    def delete(self, tag):
        if tag == "all":
            self.primitives.clear()
        else:
            for i in self.matching(tag):
                del self.primitives[i]
        self.revision += 1

    def move(self, tag, dx, dy):
        for i in self.matching(tag):
            kind, pts, style = self.primitives[i]
            self.primitives[i] = (
                kind,
                tuple(v + (dy if n % 2 else dx) for n, v in enumerate(pts)),
                style,
            )
        self.revision += 1

    def tag_raise(self, tag):
        for i in self.matching(tag):
            self.primitives[i] = self.primitives.pop(i)
        self.revision += 1

    def tag_lower(self, tag):
        items = {i: self.primitives.pop(i) for i in self.matching(tag)}
        self.primitives = items | self.primitives
        self.revision += 1

    def addtag_all(self, tag):
        for i in self.primitives:
            self.gettags(i).add(tag)

    def dtag(self, tag, remove):
        for i in self.matching(tag):
            self.gettags(i).discard(remove)

    def font_for(self, i):
        spec = self.itemcget(i, "font")
        font = QFont()
        if isinstance(spec, tuple):
            font.setFamily(spec[0])
            font.setPointSize(abs(int(spec[1])))
            font.setBold("bold" in spec)
        return font

    def bbox(self, key):
        kind, p, s = self.primitives[key]
        if kind == "text":
            x, y = p
            metrics = QFontMetricsF(self.font_for(key))
            text = str(s["text"])
            r = metrics.boundingRect(
                QRectF(0, 0, int(s.get("width", 10000)), 10000), int(Qt.TextWordWrap), text
            )
            w, h = r.width() + 3, r.height() + 2
            if float(s.get("angle", 0)) % 180 == 90:
                w, h = h, w
            anchor = s.get("anchor", "center")
            x -= 0 if "w" in anchor else w if "e" in anchor and anchor != "center" else w / 2
            y -= 0 if "n" in anchor and anchor != "center" else h if "s" in anchor else h / 2
            return int(x), int(y), int(x + w), int(y + h)
        return min(p[::2]), min(p[1::2]), max(p[::2]), max(p[1::2])

    def find_overlapping(self, x, y, right, bottom):
        hits = []
        for key, (kind, p, s) in self.primitives.items():
            if s.get("state") == "hidden" or kind != "polygon":
                continue
            a, b, c, d = self.bbox(key)
            if a <= right and b <= bottom and c >= x and d >= y:
                poly = QPolygonF([QPointF(u, v) for u, v in zip(p[::2], p[1::2])])
                if poly.containsPoint(QPointF(x, y), Qt.OddEvenFill):
                    hits.append(key)
        return hits


class RenderTarget(Widget):
    """Native Qt drawable for the existing Windows WGL renderer."""

    def __init__(self, owner):
        super().__init__(owner)
        self.surface = QWindow()
        self.visible = False
        self.place()

    def place(self, **kw):
        self.visible = True
        ratio = self.surface.devicePixelRatio()
        self.surface.resize(
            max(1, round(self.master.winfo_width() / ratio)),
            max(1, round(self.master.winfo_height() / ratio)),
        )

    def place_forget(self):
        self.visible = False

    def winfo_id(self):
        return int(self.surface.winId())

    def winfo_ismapped(self):
        return self.visible and self.master.winfo_ismapped()

    def destroy(self):
        if self._alive:
            super().destroy()
            self.surface.destroy()
