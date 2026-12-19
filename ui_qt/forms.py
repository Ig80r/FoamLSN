"""Two-way Qt controls. The case controller retains validation and dependencies."""
from . import model as controls
from .scene import Canvas
from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QWidget,
    QGridLayout,
    QLineEdit,
    QHBoxLayout,
    QListWidget,
    QAbstractItemView,
    QMenu,
    QCheckBox,
    QRadioButton,
    QPushButton,
    QPlainTextEdit,
    QSlider,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QSizePolicy,
    QSpinBox,
    QTreeWidget,
    QTreeWidgetItem,
)
from .model import ScrollForm, SectionTabs
from .viewport import View
from .bridge import populate
from .shell import label, button, Selector, decorate


class UnitInput(QWidget):
    def __init__(self, editor, unit):
        super().__init__()
        self.setObjectName("unitInput")
        self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(1, 1, 9, 1)
        row.setSpacing(4)
        row.addWidget(editor, 1)
        row.addWidget(label(unit, "unit"))
        self.setFocusProxy(editor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)


def scroll(content):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(content)
    area.setMinimumWidth(220)
    return area


class Editor(QLineEdit):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.setMinimumWidth(55)
        self.textEdited.connect(self.edit)
        self.returnPressed.connect(lambda: source.event_generate("<Return>"))

    def edit(self, value):
        self.source.set(value)

    def highlight_unit(self, active):
        container = self.parentWidget()
        if isinstance(container, UnitInput):
            container.setProperty("editing", active)
            container.style().unpolish(container)
            container.style().polish(container)
            container.update()

    def focusInEvent(self, event):
        self.highlight_unit(True)
        super().focusInEvent(event)
        self.source.event_generate("<FocusIn>")

    def focusOutEvent(self, event):
        self.highlight_unit(False)
        super().focusOutEvent(event)
        if self.source.winfo_exists():
            self.source.event_generate("<FocusOut>")


class Controls:
    def __init__(self, window, exclude=()):
        self.window = window
        self.exclude = set(exclude)
        self.nodes = {}
        self.units = {}
        self.captions = {}
        self.aligned = set()
        s = window.s
        for key, row in s.field_rows.items():
            if not row.pack_slaves():
                continue
            caption = row.pack_slaves()[0]
            title = str(caption["text"])
            if key in ("length", "height", "depth", "name", "mode"):
                self.aligned.add(caption)
            if key in ("length", "height", "depth"):
                self.units[s.form[key][1]] = "m"
            elif (
                title.endswith((" (m)", " (m/s)", " (s)"))
                and isinstance(s.form[key][1], controls.Entry)
                and not isinstance(s.form[key][1], controls.Combobox)
            ):
                name, unit = title.rsplit(" (", 1)
                self.units[s.form[key][1]] = unit[:-1]
                self.captions[caption] = name
        self.layout_keys = {}
        self.refreshers = {}

    def node(self, t):
        if t not in self.nodes:
            q, callback = self.create(t)
            self.nodes[t] = q
            t.control = q
            self.refreshers[t] = callback
        return self.nodes[t]

    def sync(self, t):
        q = self.node(t)
        if not t.winfo_exists():
            return
        with QSignalBlocker(q):
            if isinstance(t, controls.Widget):
                q.setEnabled(not t.instate(["disabled"]))
            if not isinstance(t, Canvas):
                t.resize_model(q.width(), q.height())
            self.refreshers[t]()

    def create(self, t):
        if t is self.window.s.insertion_panel.body:
            return self.particle_split(t)
        if isinstance(t, Canvas):
            q = View(t)
            return q, q.sync
        if isinstance(t, ScrollForm):
            return scroll(self.node(t.body)), lambda: self.sync(t.body)
        if isinstance(t, controls.Notebook) and not isinstance(t, controls.Panedwindow):
            return self.tabs(t)
        if isinstance(t, controls.Panedwindow):
            q = QSplitter(Qt.Horizontal if str(t["orient"]) == "horizontal" else Qt.Vertical)
            q.setChildrenCollapsible(False)

            def panes():
                for i, key in enumerate(t.panes()):
                    child = t.nametowidget(str(key))
                    if q.indexOf(self.node(child)) < 0:
                        q.addWidget(self.node(child))
                        q.setStretchFactor(i, int(t.pane(i, "weight")))
                    self.sync(child)

            return q, panes
        if isinstance(t, controls.Combobox):
            q = Selector()
            q.setSizeAdjustPolicy(Selector.AdjustToMinimumContentsLengthWithIcon)
            q.setMinimumContentsLength(5)
            q.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

            def select(i):
                t.current(i)
                t.event_generate("<<ComboboxSelected>>")

            q.activated.connect(select)

            def refresh():
                values = tuple(map(str, t["values"]))
                if getattr(q, "choices", None) != values:
                    q.clear()
                    q.addItems(values)
                    q.choices = values
                editable = str(t["state"]) == "normal"
                if q.isEditable() != editable:
                    q.setEditable(editable)
                    if editable:
                        q.lineEdit().textEdited.connect(t.set)
                if q.isEditable() and q.lineEdit().hasFocus():
                    return
                if q.currentIndex() != t.current():
                    q.setCurrentIndex(t.current())
                if t.current() < 0:
                    q.setPlaceholderText(t.get())
                    if q.isEditable():
                        q.setEditText(t.get())
                q.setToolTip(t.get())

            return q, refresh
        if isinstance(t, controls.Spinbox):
            q = QSpinBox()

            def change(value):
                t.set(value)
                if t["command"]:
                    t["command"]()

            q.valueChanged.connect(change)

            def spin():
                q.setRange(int(float(t["from"])), int(float(t["to"])))
                q.setValue(int(float(t.get() or 1)))

            return q, spin
        if isinstance(t, controls.Entry) and not isinstance(t, (controls.Text, controls.Scale)):
            q = Editor(t)

            def field():
                if q.text() != str(t.get()) and not q.hasFocus():
                    q.setText(str(t.get()))
                q.setReadOnly(str(t["state"]) == "readonly")

            return (UnitInput(q, self.units[t]) if t in self.units else q), field
        if isinstance(t, controls.Listbox):
            q = QListWidget()
            q.setFixedHeight(max(78, min(int(t["height"]) * 24, 210)))
            if str(t["selectmode"]) in ("extended", "multiple"):
                q.setSelectionMode(QAbstractItemView.ExtendedSelection)

            def choose():
                t.selection_clear(0, "end")
                for item in q.selectedItems():
                    t.selection_set(q.row(item))
                t.event_generate("<<ListboxSelect>>")

            q.itemSelectionChanged.connect(choose)
            if t is self.window.s.solid_list:
                q.itemDoubleClicked.connect(lambda *_: self.window.s.edit_solid())
            if t is self.window.s.region_list:
                q.itemDoubleClicked.connect(lambda *_: self.window.s.edit_region())

            def items():
                values = t.get(0, "end")
                if getattr(q, "rows", None) != values:
                    q.clear()
                    q.addItems(list(values))
                    q.rows = values
                selected = set(t.curselection())
                if selected != {q.row(item) for item in q.selectedItems()}:
                    q.clearSelection()
                    for i in selected:
                        q.item(i).setSelected(True)
                        q.scrollToItem(q.item(i))

            return q, items
        if isinstance(t, controls.Menubutton):
            q = QPushButton(t["text"])
            decorate(q, str(t["text"]))
            menu = QMenu(q)
            q.setMenu(menu)
            menu.aboutToShow.connect(
                lambda: populate(menu, t.nametowidget(str(t["menu"])), self.window)
            )
            return q, lambda: None
        if isinstance(t, (controls.Checkbutton, controls.Radiobutton)):
            q = QRadioButton() if isinstance(t, controls.Radiobutton) else QCheckBox()
            q.setAutoExclusive(False)
            decorate(q, str(t["text"]))
            q.clicked.connect(lambda *_: t.invoke())

            def check():
                q.setText(str(t["text"]))
                q.setChecked(t.instate(["selected"]))

            return q, check
        if isinstance(t, controls.Button):
            q = button(
                "",
                t.invoke,
                "primary" if isinstance(t, controls.Button) and "Accent" in str(t["style"]) else "",
            )

            decorate(q, str(t["text"]))
            if str(t["text"]).split(" ")[0] in ("Editar", "Remover"):
                q.setObjectName("compact")

            def update_button():
                q.setText(str(t["text"]))
                if t.custom_background:
                    from PySide6.QtGui import QIcon, QPixmap, QColor

                    color = str(t["background"])
                    if getattr(q, "swatch", None) != color:
                        icon = QPixmap(16, 16)
                        icon.fill(QColor(color))
                        q.setIcon(QIcon(icon))
                        q.swatch = color

            return q, update_button
        if isinstance(t, controls.Label):
            q = label(
                "", "section" if isinstance(t, controls.Label) and "Section." in str(t["style"]) else ""
            )
            q.setWordWrap(True)

            if t in self.aligned:
                q.setFixedWidth(max(112, q.fontMetrics().horizontalAdvance("Comprimento X") + 6))

            def caption():
                title = self.captions.get(t, str(t["text"]))
                q.setText(
                    {
                        "ESCOAMENTO INCOMPRESSÍVEL": "Escoamento incompressível",
                        "CONDIÇÕES NAS FRONTEIRAS": "Condições nas fronteiras",
                        "RESUMO": "Resumo",
                        "PROJETO": "Projeto",
                        "GEOMETRIA  ·  METROS": "Domínio",
                        "OBSTÁCULOS SÓLIDOS": "Obstáculos sólidos",
                        "REGIÕES DE REFINAMENTO": "Regiões de refinamento",
                    }.get(title, title)
                )

            return q, caption
        if isinstance(t, controls.Text):
            q = QPlainTextEdit()
            q.setMinimumHeight(95)

            def edit_text():
                t.delete("1.0", "end")
                t.insert("1.0", q.toPlainText())

            q.textChanged.connect(edit_text)

            def text():
                q.setReadOnly(str(t["state"]) == "disabled")
                value = t.get("1.0", "end-1c")
                if q.toPlainText() != value:
                    q.setPlainText(value)

            return q, text
        if isinstance(t, controls.Scale):
            q = QSlider(Qt.Horizontal)
            q.setRange(0, 10000)
            q.valueChanged.connect(
                lambda v: t.set(float(t["from"]) + (float(t["to"]) - float(t["from"])) * v / 10000)
            )
            q.actionTriggered.connect(
                lambda _: t.after_idle(t.event_generate, "<KeyRelease>")
                if not q.isSliderDown()
                else None
            )
            q.sliderReleased.connect(lambda: t.event_generate("<ButtonRelease-1>"))

            def position():
                size = float(t["to"]) - float(t["from"])
                if size:
                    q.setValue(round((float(t.get()) - float(t["from"])) * 10000 / size))

            return q, position
        if isinstance(t, controls.Treeview):
            return self.tree(t)
        return self.group(t)

    def particle_split(self, t):
        editor = self.window.s.insertion_panel
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        for child in (editor.sidebar, editor.display):
            split.addWidget(self.node(child))
        split.setStretchFactor(1, 1)
        split.setSizes([325, 840])

        def sync():
            orientation = Qt.Vertical if split.width() < 740 else Qt.Horizontal
            if split.orientation() != orientation:
                split.setOrientation(orientation)
                split.setSizes([240, 420] if orientation == Qt.Vertical else [325, 840])
            self.sync(editor.sidebar)
            self.sync(editor.display)

        return split, sync

    def group(self, t):
        q = QWidget()
        layout = QGridLayout(q)
        layout.setContentsMargins(1, 2, 1, 2)
        layout.setSpacing(5)

        def arrange():
            grid = t.grid_slaves()
            children = [
                c
                for c in (grid or t.pack_slaves())
                if c not in self.exclude and not isinstance(c, controls.Scrollbar)
            ]
            key = (
                tuple((c, tuple(c.grid_info().items())) for c in children) if grid else tuple(children)
            )
            if self.layout_keys.get(t) != key:
                self.layout_keys[t] = key
                while layout.count():
                    layout.takeAt(0).widget().hide()
                row = col = 0
                for child in children:
                    item = self.node(child)
                    if grid:
                        g = child.grid_info()
                        layout.addWidget(
                            item,
                            int(g["row"]),
                            int(g["column"]),
                            int(g["rowspan"]),
                            int(g["columnspan"]),
                        )
                    else:
                        side = str(child.pack_info()["side"])
                        if side in ("top", "bottom") and col:
                            row += 1
                            col = 0
                        layout.addWidget(item, row, col)
                        if child in self.aligned:
                            layout.setColumnStretch(1, 1)
                        if side in ("top", "bottom"):
                            row += 1
                        else:
                            col += 1
                    item.show()
                if not any(
                    c is self.window.s.insertion_panel.body
                    or isinstance(
                        c, (Canvas, controls.Text, controls.Panedwindow, ScrollForm, SectionTabs)
                    )
                    for c in children
                ):
                    layout.setAlignment(Qt.AlignTop)
            for c in children:
                self.sync(c)

        return q, arrange

    def tabs(self, t):
        q = QTabWidget()

        def select(i):
            if 0 <= i < len(t.tabs()):
                t.select(t.tabs()[i])

        q.currentChanged.connect(select)

        def refresh():
            keys = tuple(t.tabs())
            if getattr(q, "keys", None) != keys:
                q.clear()
                for key in keys:
                    page = t.nametowidget(key)
                    q.addTab(self.node(page), str(t.tab(key, "text")))
                    q.setTabToolTip(q.count() - 1, getattr(t, "descriptions", {}).get(key, ""))
                q.keys = keys
            if t.select() in keys:
                q.setCurrentIndex(keys.index(t.select()))
                q.setTabToolTip(q.currentIndex(), t.descriptions.get(t.select(), ""))
                self.sync(t.nametowidget(t.select()))

        return q, refresh

    def tree(self, t):
        q = QTreeWidget()
        cols = tuple(t["columns"])
        heads = list(cols) if "tree" not in str(t["show"]) else ["#0", *cols]
        q.setHeaderLabels([t.heading(c, "text") for c in heads])
        for i, h in enumerate(heads):
            q.setColumnWidth(i, int(t.column(h, "width")))
        q.setSelectionMode(
            QAbstractItemView.SingleSelection
            if t["selectmode"] == "browse"
            else QAbstractItemView.ExtendedSelection
        )
        owner = t.winfo_toplevel()
        if hasattr(owner, "help_selected"):
            q.itemClicked.connect(
                lambda item, col: owner.help_selected() if cols[col] == "help" else None
            )
            q.itemDoubleClicked.connect(
                lambda item, col: owner.apply() if cols[col] != "help" else None
            )
            from PySide6.QtGui import QShortcut

            QShortcut("F1", q, activated=owner.help_selected)

        def select():
            ids = [i.data(0, Qt.UserRole) for i in q.selectedItems()]
            t.selection_set(ids)
            if ids:
                t.focus(ids[-1])

        q.itemSelectionChanged.connect(select)

        def refresh():
            rows = [
                (key, str(t.item(key, "text")), tuple(map(str, t.item(key, "values"))))
                for key in t.get_children()
            ]
            if getattr(q, "rows", None) != rows:
                q.clear()
                for key, name, values in rows:
                    item = QTreeWidgetItem(([name] if "#0" in heads else []) + list(values))
                    item.setData(0, Qt.UserRole, key)
                    q.addTopLevelItem(item)
                q.rows = rows
            selected = set(t.selection())
            for i, row in enumerate(rows):
                q.topLevelItem(i).setSelected(row[0] in selected)

        return q, refresh
