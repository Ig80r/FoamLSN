"""Presentation data for the shared case controller. No native widget tree here.

Form declarations retain the controller's existing layout and command vocabulary.
Their only visible representation is built by forms.Controls using Qt widgets.
"""
from itertools import count
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication

filedialog, messagebox, simpledialog, colorchooser = (SimpleNamespace() for _ in range(4))
_serial = count()


class Variable:
    convert = staticmethod(str)
    default = ""

    def __init__(self, master=None, value=None, **options):
        self.value = self.default if value is None else self.convert(value)
        self.listeners = []
        self.notifying = False

    def get(self):
        return self.value

    def set(self, value):
        self.value = self.convert(value)
        if not self.notifying:
            self.notifying = True
            try:
                for callback in reversed(self.listeners):
                    callback(str(self), "", "write")
            finally:
                self.notifying = False

    def trace_add(self, mode, callback):
        if mode != "write":
            raise ValueError(mode)
        self.listeners.append(callback)


StringVar = Variable


class BooleanVar(Variable):
    default = False
    convert = staticmethod(lambda value: str(value).lower() not in ("false", "off", "0", "no", ""))


class DoubleVar(Variable):
    default = 0.0
    convert = staticmethod(float)


class IntVar(Variable):
    default = 0
    convert = staticmethod(lambda value: int(float(value)))


class Widget:
    def __init__(self, master=None, **options):
        self.master = master
        self._key = f"control-{next(_serial)}"
        self._children = []
        self._order = []
        self._manager = ""
        self._layout = {}
        self._bindings = {}
        if "bg" in options:
            options["background"] = options.pop("bg")
        self.custom_background = "background" in options or "bg" in options
        self._opts = {"state": "normal", "background": "#151b1a", "foreground": "#dce5dd", **options}
        self._alive = True
        self._size = (800, 500)
        self._timers = set()
        self._grid_weights = {}
        self.control = None
        if master is not None:
            master._children.append(self)
            self._root().registry[self._key] = self

    def __str__(self):
        return self._key

    def _root(self):
        return self.master._root() if self.master is not None else self

    def nametowidget(self, key):
        return self._root().registry[str(key)]

    def configure(self, **options):
        if "bg" in options:
            options["background"] = options.pop("bg")
        if "background" in options:
            self.custom_background = True
        self._opts.update(options)

    def cget(self, key):
        if key == "text" and self._opts.get("textvariable") is not None:
            return self._opts["textvariable"].get()
        return self._opts.get(key, self._opts.get(key + "_", ""))

    __getitem__ = cget

    def __setitem__(self, key, value):
        self.configure(**{key: value})

    def winfo_class(self):
        return "T" + type(self).__name__

    def winfo_children(self):
        return list(self._children)

    def winfo_toplevel(self):
        return self if isinstance(self, WindowModel) else self.master.winfo_toplevel()

    def winfo_exists(self):
        return self._alive

    def winfo_manager(self):
        return self._manager

    def winfo_ismapped(self):
        if not self._alive:
            return False
        if self.control is not None:
            return self.control.isVisible()
        return self.master is None or (bool(self._manager) and self.master.winfo_ismapped())

    winfo_viewable = winfo_ismapped

    def winfo_width(self):
        return self._size[0]

    def winfo_height(self):
        return self._size[1]

    def winfo_rgb(self, color):
        rgb = QColor(color)
        return tuple(257 * v for v in rgb.getRgb()[:3])

    def resize_model(self, w, h):
        if self._size != (w, h):
            self._size = (w, h)
            self.event_generate("<Configure>", width=w, height=h)

    def _manage(self, mode, options):
        order = self.master._order
        if self not in order or options.get("before") or options.get("after"):
            if self in order:
                order.remove(self)
            target = options.get("before") or options.get("after")
            index = (
                order.index(target) + int(bool(options.get("after"))) if target in order else len(order)
            )
            order.insert(index, self)
        if self._manager != mode:
            self._layout = {}
        self._manager = mode
        self._layout.update(options)

    def pack(self, **options):
        self._manage("pack", options)

    def pack_forget(self):
        if self.master and self in self.master._order:
            self.master._order.remove(self)
        self._manager = ""

    grid_forget = pack_forget

    def pack_info(self):
        return {"side": "top", **self._layout}

    def pack_slaves(self):
        return [w for w in self._order if w._manager == "pack"]

    def grid(self, **options):
        if "row" not in options:
            options["row"] = self.master.grid_size()[1]
        self._manage("grid", options)

    def grid_info(self):
        return {"row": 0, "column": 0, "rowspan": 1, "columnspan": 1, **self._layout}

    def grid_slaves(self):
        return [w for w in self._order if w._manager == "grid"]

    def grid_size(self):
        return tuple(
            max(
                (w.grid_info()[axis] + w.grid_info()[axis + "span"] for w in self.grid_slaves()),
                default=0,
            )
            for axis in ("column", "row")
        )

    def columnconfigure(self, index, **kw):
        self._grid_weights["column", index] = kw

    def rowconfigure(self, index, **kw):
        self._grid_weights["row", index] = kw

    def bind(self, event, callback=None, add=None):
        if callback is None:
            return self._bindings.get(event, ())
        if not add:
            self._bindings[event] = []
        self._bindings.setdefault(event, []).append(callback)

    def event_generate(self, event, when=None, **data):
        if when == "tail":
            return self.after_idle(self.event_generate, event, **data)
        if event == "<Motion>":
            for button in (1, 2, 3):
                if data.get("state", 0) & (128 << button) and self.bind(f"<B{button}-Motion>"):
                    event = f"<B{button}-Motion>"
                    break
        data.setdefault("x_root", data.get("x", 0))
        data.setdefault("y_root", data.get("y", 0))
        data.setdefault("state", 0)
        e = SimpleNamespace(widget=self, **data)
        for callback in self._bindings.get(event, ()):
            if callback(e) == "break":
                break

    def after(self, delay, callback, *args, **kw):
        timer = QTimer()
        timer.setSingleShot(True)
        self._timers.add(timer)

        def run():
            self._timers.discard(timer)
            timer.deleteLater()
            if self._alive:
                callback(*args, **kw)

        timer.timeout.connect(run)
        timer.start(max(0, int(delay)))
        return timer

    def after_idle(self, callback, *args, **kw):
        return self.after(0, callback, *args, **kw)

    def after_cancel(self, timer):
        if timer in self._timers:
            self._timers.discard(timer)
            timer.stop()
            timer.deleteLater()

    def focus_set(self):
        if self.control:
            self.control.setFocus()

    def focus_get(self):
        return getattr(QApplication.focusWidget(), "source", None)

    def destroy(self):
        if not self._alive:
            return
        self._alive = False
        self.event_generate("<Destroy>")
        for timer in tuple(self._timers):
            self.after_cancel(timer)
        for child in list(self._children):
            child.destroy()
        if self.master is not None:
            self.pack_forget()
            self.master._children.remove(self)
            self._root().registry.pop(self._key, None)
        self.control = None

    def state(self, items):
        for item in items:
            if item == "disabled":
                self.configure(state="disabled")
            elif item == "!disabled":
                self.configure(state="normal")

    def instate(self, items):
        return all(self.cget("state") == item for item in items)

    def yview(self, *args):
        if self.control and hasattr(self.control, "verticalScrollBar"):
            bar = self.control.verticalScrollBar()
            if args and args[0] == "moveto":
                bar.setValue(round(float(args[1]) * bar.maximum()))
            return (0, 1) if not bar.maximum() else (bar.value() / bar.maximum(), 1)
        return (0, 1)


Misc = Widget


class Frame(Widget):
    pass


class Label(Widget):
    pass


class WindowModel(Widget):
    def __init__(self, master=None, **kw):
        super().__init__(master, **kw)
        self._title = ""
        self._size = (440, 355)
        self._minimum = (0, 0)
        self.modal = False

    def title(self, name=None):
        if name is not None:
            self._title = name
        return self._title

    def geometry(self, geometry):
        width, height = geometry.split("+")[0].split("x")
        self._size = (int(width), int(height))

    def minsize(self, w, h):
        self._minimum = (w, h)

    def transient(self, parent):
        self.owner = parent

    def grab_set(self):
        self.modal = True

    def grab_release(self):
        self.modal = False

    def protocol(self, key, fn):
        self.bind(key, fn)

    def option_add(self, key, value):
        self._opts[key] = value


class ApplicationModel(WindowModel):
    def __init__(self):
        super().__init__()
        self.registry = {}
        self.dialogs = {}
        self.styles = {}


class Toplevel(WindowModel):
    def __init__(self, master, **kw):
        super().__init__(master, **kw)
        self._root().dialogs[self] = None

    def winfo_ismapped(self):
        return self._alive


class Style:
    def __init__(self, parent):
        self.styles = parent._root().styles

    def theme_use(self, name):
        self.styles["theme"] = name

    def configure(self, name, **kw):
        self.styles.setdefault(name, {}).update(kw)

    def map(self, name, **kw):
        self.styles[name, "map"] = kw

    def layout(self, name, data):
        self.styles[name, "layout"] = data

    def lookup(self, name, key):
        return self.styles.get(name, {}).get(key, self.styles.get(".", {}).get(key, ""))


class Button(Widget):
    def invoke(self):
        if not self.instate(["disabled"]) and self["command"]:
            return self["command"]()


class Menubutton(Button):
    pass


class Checkbutton(Button):
    def instate(self, items):
        if "selected" in items:
            return self["variable"].get() == self._opts.get("value", True)
        return super().instate(items)

    def invoke(self):
        if not self.instate(["disabled"]):
            var = self["variable"]
            var.set(self._opts.get("value", not var.get()))
            return super().invoke()


class Radiobutton(Checkbutton):
    pass


class Entry(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self._value = kw.get("textvariable") or kw.get("variable") or StringVar()

    def get(self):
        return self._value.get()

    def set(self, value):
        self._value.set(value)

    def delete(self, *args):
        self.set("")

    def insert(self, index, text):
        self.set(self.get() + text if index == "end" else text)


class Spinbox(Entry):
    pass


class Text(Entry):
    def get(self, *args):
        return super().get()

    def see(self, index):
        if self.control:
            self.control.ensureCursorVisible()


class Combobox(Entry):
    def current(self, i=None):
        values = tuple(map(str, self["values"]))
        if i is not None:
            self.set(values[i])
        return values.index(self.get()) if self.get() in values else -1


class Scale(Entry):
    def get(self):
        return float(super().get() or 0)

    def set(self, value):
        super().set(value)
        if self["command"]:
            self["command"](str(value))


class Scrollbar(Widget):
    def set(self, first, last):
        self.range = (first, last)


class Progressbar(Widget):
    def start(self, interval):
        self.running = True

    def stop(self):
        self.running = False

    def step(self, delta):
        self.configure(value=(self._opts.get("value", 0) + delta) % 100)


class Listbox(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.rows = []
        self.selected = set()

    def insert(self, index, *items):
        self.rows.extend(items)

    def delete(self, first, last=None):
        del self.rows[first : None if last == "end" else (first if last is None else last) + 1]
        self.selected.clear()

    def get(self, first, last=None):
        if last is None:
            return self.rows[first]
        return tuple(self.rows[first : None if last == "end" else last + 1])

    def selection_set(self, index):
        if index == "end":
            index = len(self.rows) - 1
        if 0 <= index < len(self.rows):
            self.selected.add(index)

    def selection_clear(self, *args):
        self.selected.clear()

    def curselection(self):
        return tuple(sorted(self.selected))

    def see(self, index):
        if self.control and self.control.item(index):
            self.control.scrollToItem(self.control.item(index))


class Treeview(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.rows = {}
        self.headings = {}
        self.columns = {}
        self.chosen = ()

    def heading(self, key, option=None, **kw):
        return self._column_option(self.headings, key, option, kw)

    def column(self, key, option=None, **kw):
        return self._column_option(self.columns, key, option, kw)

    def _column_option(self, table, key, option, kw):
        data = table.setdefault(key, {"width": 120, "text": key})
        data.update(kw)
        if option:
            return data[option]

    def insert(self, parent, index, iid=None, **kw):
        key = str(iid if iid is not None else next(_serial))
        self.rows[key] = {"text": "", "values": (), **kw}
        return key

    def get_children(self):
        return tuple(self.rows)

    def item(self, key, field):
        return self.rows[key][field]

    def exists(self, key):
        return key in self.rows

    def focus(self, key):
        self.focused = key

    def see(self, key):
        self.focus(key)

    def delete(self, *keys):
        for key in keys:
            self.rows.pop(key, None)
        self.chosen = tuple(k for k in self.chosen if k in self.rows)

    def selection(self):
        return self.chosen

    def selection_set(self, keys):
        selection = (keys,) if isinstance(keys, str) else tuple(keys)
        if selection != self.chosen:
            self.chosen = selection
            self.event_generate("<<TreeviewSelect>>", when="tail")


class Menu(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.entries = []

    def add_command(self, **kw):
        self.entries.append({"type": "command", "state": "normal", "accelerator": "", **kw})

    def add_separator(self):
        self.entries.append({"type": "separator"})

    def index(self, key):
        if key == "end":
            return len(self.entries) - 1 if self.entries else None
        if isinstance(key, int):
            return key
        return next(i for i, e in enumerate(self.entries) if e.get("label") == key)

    def delete(self, first, last):
        del self.entries[first : self.index(last) + 1 if self.entries else None]

    def type(self, i):
        return self.entries[i]["type"]

    def entryconfigure(self, key, **kw):
        self.entries[self.index(key)].update(kw)

    def entrycget(self, i, key):
        return self.entries[i][key]

    def invoke(self, i):
        action = self.entries[i]
        if action["state"] != "disabled":
            return action["command"]()

    def popup(self):
        self._root().popup(self)


class Notebook(Widget):
    def __init__(self, parent, **kw):
        super().__init__(parent, **kw)
        self.pages = {}
        self.description = Variable()
        self.descriptions = {}
        self.active = None

    def _key_for(self, page):
        if isinstance(page, int):
            return self.tabs()[page]
        return self.active if page == "current" else str(page)

    def add(self, page, **kw):
        self.descriptions[str(page)] = kw.pop("description", "")
        self.pages[str(page)] = kw
        page._manager = "tab"
        if self.active is None:
            self.active = str(page)

    def select(self, page=None):
        if page is not None:
            key = self._key_for(page)
            if key != self.active and key in self.pages:
                self.active = key
                self.event_generate("<<NotebookTabChanged>>", when="tail")
        return self.active

    def tabs(self):
        return tuple(self.pages)

    def tab(self, page, option=None, **kw):
        data = self.pages[self._key_for(page)]
        data.update(kw)
        return data[option] if option else data

    def index(self, page):
        return self.tabs().index(self._key_for(page))

    def forget(self, page):
        key = self._key_for(page)
        self.pages.pop(key, None)
        if key == self.active:
            self.active = next(iter(self.pages), None)
            self.event_generate("<<NotebookTabChanged>>", when="tail")


class Panedwindow(Notebook):
    def panes(self):
        return self.tabs()

    def pane(self, i, option):
        return self.tab(i, option)

    def sashpos(self, i, value=None):
        if value is not None:
            self._opts[i] = value
        return self._opts.get(i, 0)


class ScrollForm(Frame):
    def __init__(self, parent, width=310):
        super().__init__(parent, width=width)
        self.canvas = self
        self.body = Frame(self)

    def yview_moveto(self, fraction):
        self.yview("moveto", fraction)


SectionTabs = Notebook
