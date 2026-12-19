"""Interactive Qt surface for the controller's retained drawing and picking model."""
from math import hypot
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QPainter, QImage, QPen, QColor, QPolygonF
from PySide6.QtWidgets import QWidget, QSizePolicy


class View(QWidget):
    def __init__(self, model):
        super().__init__()
        self.model = model
        self.frame = QImage()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(190, 140)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.target = QRectF()
        self.pressed = 0
        self.last_revision = -1
        model.scene_rgb = self.scene_rgb

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_surface()
        self.model.event_generate("<Map>")
        self.model.event_generate("<Configure>")

    def hideEvent(self, event):
        self.model.event_generate("<Unmap>")
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_surface()

    def fit_surface(self):
        m = self.model
        scale = self.devicePixelRatioF()
        m.resize_model(round(self.width() * scale), round(self.height() * scale))
        gpu = getattr(m, "gpu", None)
        if gpu and gpu.visible:
            gpu.frame.place()

    def sync(self):
        m = self.model
        if self.underMouse() and not self.pressed and self.last_revision != m.revision:
            self.update_cursor()
        if not self.isVisible() or self.last_revision == m.revision:
            return
        w, h = m.winfo_width(), m.winfo_height()
        gpu = getattr(m, "gpu", None)
        rgb = getattr(m, "frame_rgb", None)
        if gpu and gpu.visible and rgb and rgb[:2] == (w, h):
            self.frame = QImage(rgb[2], w, h, 3 * w, QImage.Format_RGB888).copy()
        else:
            self.frame = self.draw_scene(w, h)
        self.last_revision = m.revision
        self.update()

    def scene_rgb(self, w, h):
        image = self.draw_scene(w, h).convertToFormat(QImage.Format_RGB888)
        data = bytes(image.constBits())
        stride = image.bytesPerLine()
        return b"".join(data[i : i + 3 * w] for i in range(0, h * stride, stride))

    def draw_scene(self, w, h):
        m = self.model
        image = QImage(w, h, QImage.Format_RGB32)
        image.fill(QColor(m.cget("background")))
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        try:
            for item in m.find_all():
                kind = m.type(item)
                opt = lambda key: m.itemcget(item, key)
                if opt("state") == "hidden":
                    continue
                pts = m.coords(item)
                if kind == "edges":
                    painter.save()
                    painter.translate(*pts)
                    painter.scale(opt("scale"), -opt("scale"))
                    painter.setPen(QPen(QColor(opt("fill")), 0))
                    painter.drawPath(opt("path"))
                    painter.restore()
                    continue
                if kind == "image":
                    painter.drawImage(QPointF(*pts), opt("image").image)
                    continue
                if kind == "text":
                    painter.setFont(m.font_for(item))
                    painter.setPen(QColor(opt("fill")))
                    x, y, r, b = m.bbox(item)
                    painter.save()
                    rect = QRectF(x, y, r - x + 5, b - y + 4)
                    painter.translate(rect.center())
                    angle = float(opt("angle") or 0)
                    if angle:
                        painter.rotate(-angle)
                        if angle % 180 == 90:
                            rect = rect.transposed()
                    rect.moveCenter(QPointF(0, 0))
                    painter.drawText(rect, Qt.AlignCenter | Qt.TextWordWrap, str(opt("text")))
                    painter.restore()
                    continue
                if kind not in ("line", "rectangle", "oval", "polygon"):
                    continue
                fill = opt("fill")
                outline = fill if kind == "line" else opt("outline")
                pen = QPen(QColor(outline), float(opt("width") or 1)) if outline else QPen(Qt.NoPen)
                if opt("dash"):
                    pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
                painter.setBrush(QColor(fill) if fill and kind != "line" else Qt.NoBrush)
                if kind in ("line", "polygon"):
                    path = QPolygonF([QPointF(x, y) for x, y in zip(pts[::2], pts[1::2])])
                    (painter.drawPolyline if kind == "line" else painter.drawPolygon)(path)
                    if kind == "line" and opt("arrow") == "last" and len(pts) >= 4:
                        x0, y0, x, y = pts[-4:]
                        length = hypot(x - x0, y - y0)
                        if length:
                            ux, uy = (x - x0) / length, (y - y0) / length
                            a, b, c = map(float, opt("arrowshape").split())
                            painter.setBrush(QColor(fill))
                            painter.drawPolygon(
                                QPolygonF(
                                    [
                                        QPointF(x - u * ux - v * uy, y - u * uy + v * ux)
                                        for u, v in ((0, 0), (b, c), (a, 0), (b, -c))
                                    ]
                                )
                            )
                else:
                    rect = QRectF(QPointF(*pts[:2]), QPointF(*pts[2:]))
                    (painter.drawRect if kind == "rectangle" else painter.drawEllipse)(rect)
        finally:
            painter.end()
        return image

    def paintEvent(self, event):
        if self.frame.isNull():
            return
        p = QPainter(self)
        self.update_target()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(self.target, self.frame)
        p.end()

    def update_target(self):
        size = self.frame.size().scaled(self.size(), Qt.KeepAspectRatio)
        self.target = QRectF(0, 0, size.width(), size.height())
        self.target.moveCenter(QRectF(self.rect()).center())

    def forward(self, event, sequence, **kw):
        self.update_target()
        if self.target.isEmpty():
            return
        point = event.position() - self.target.topLeft()
        x = round(point.x() * self.frame.width() / self.target.width())
        y = round(point.y() * self.frame.height() / self.target.height())
        state = int(bool(event.modifiers() & Qt.ShiftModifier)) | (
            4 if event.modifiers() & Qt.ControlModifier else 0
        )
        if self.pressed and sequence == "<Motion>":
            state |= 128 << self.pressed
        self.model.event_generate(sequence, x=x, y=y, state=state, **kw)

    def update_cursor(self):
        m = self.model
        if self.pressed:
            shape = Qt.ClosedHandCursor
        elif getattr(m, "draft", None) is not None:
            shape = {"move": Qt.OpenHandCursor, "node": Qt.PointingHandCursor}.get(
                m.draft_tool, Qt.CrossCursor
            )
        elif getattr(m, "hits", None) and hasattr(m, "particle_drag") and not self.target.isEmpty():
            p = self.mapFromGlobal(self.cursor().pos())
            x = (p.x() - self.target.x()) * self.frame.width() / self.target.width()
            y = (p.y() - self.target.y()) * self.frame.height() / self.target.height()
            shape = (
                Qt.OpenHandCursor
                if any((x - u) ** 2 + (y - v) ** 2 <= 196 for u, v, _ in m.hits)
                else Qt.ArrowCursor
            )
        elif getattr(m, "manipulation_enabled", False) and not self.target.isEmpty():
            p = self.mapFromGlobal(self.cursor().pos())
            x = (p.x() - self.target.x()) * self.frame.width() / self.target.width()
            y = (p.y() - self.target.y()) * self.frame.height() / self.target.height()
            handle = getattr(m, "handle", None)
            if handle and hypot(x - handle[0], y - handle[1]) <= 11:
                shape = Qt.SizeFDiagCursor
            else:
                shape = (
                    Qt.PointingHandCursor
                    if getattr(m, "object_hits", None) and self.over_object(x, y)
                    else Qt.ArrowCursor
                )
        else:
            shape = Qt.ArrowCursor
        if self.cursor().shape() != shape:
            self.setCursor(shape)

    def over_object(self, x, y):
        from foamstudio.viewport import inside

        if getattr(self, "hit_revision", None) != self.model.revision:
            self.hit_revision = self.model.revision
            self.bounds = []
            for _, poly, _ in reversed(self.model.object_hits):
                if poly:
                    xs, ys = zip(*poly)
                    self.bounds.append((min(xs), max(xs), min(ys), max(ys), poly))
        return any(
            a <= x <= b and c <= y <= d and inside((x, y), poly) for a, b, c, d, poly in self.bounds
        )

    def mousePressEvent(self, event):
        self.pressed = {Qt.LeftButton: 1, Qt.MiddleButton: 2, Qt.RightButton: 3}.get(event.button(), 0)
        if self.pressed:
            self.forward(event, f"<ButtonPress-{self.pressed}>")
            self.update_cursor()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton and self.model.bind("<Double-Button-1>"):
            self.forward(event, "<Double-Button-1>")
        else:
            self.mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.pressed:
            self.forward(event, f"<ButtonRelease-{self.pressed}>")
        self.pressed = 0
        self.update_cursor()

    def mouseMoveEvent(self, event):
        if not self.pressed:
            self.update_cursor()
        if self.pressed or self.model.bind("<Motion>"):
            self.forward(event, "<Motion>")

    def leaveEvent(self, event):
        self.model.event_generate("<Leave>")

    def wheelEvent(self, event):
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if delta:
            self.forward(event, "<MouseWheel>", num=0, delta=delta)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.model.bind("<Escape>"):
            self.model.event_generate("<Escape>")
        elif event.key() == Qt.Key_Delete and hasattr(self.model, "_draft_command"):
            self.model._draft_command("remove_node")
        else:
            super().keyPressEvent(event)
