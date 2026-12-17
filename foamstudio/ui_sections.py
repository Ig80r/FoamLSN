"""Clear section navigation and scrollable forms for the desktop workspace."""

import math
import tkinter as tk
from tkinter import ttk


class SectionTabs(ttk.Frame):
    """Notebook-compatible pages with an equal-size, wrapping section selector."""
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        style = ttk.Style(self)
        style.layout("Section.TNotebook.Tab", [])
        self.bar = ttk.Frame(self, style="SectionNav.TFrame", padding=4)
        self.bar.pack(fill="x", pady=(0, 8))
        self.description = tk.StringVar(master=self)
        self.caption = ttk.Label(self, textvariable=self.description, style="Muted.TLabel", justify="left")
        self.caption.pack(fill="x", pady=(0, 10))
        self.notebook = ttk.Notebook(self, style="Section.TNotebook")
        self.notebook.pack(fill="both", expand=True)
        self.buttons = {}
        self.descriptions = {}
        self.columns = 0
        self.grid_columns = 0
        self.bar.bind("<Configure>", self._layout)
        self.notebook.bind("<<NotebookTabChanged>>", self._changed)

    def add(self, child, **kwargs):
        self.descriptions[str(child)] = kwargs.pop("description", "")
        self.notebook.add(child, **kwargs)
        self._buttons()

    def forget(self, child):
        self.notebook.forget(child)
        self._buttons()

    def tabs(self):
        return self.notebook.tabs()

    def select(self, child=None):
        if child is None:
            return self.notebook.select()
        self.notebook.select(child)
        self._changed()

    def tab(self, child, option=None, **kwargs):
        result = self.notebook.tab(child, option, **kwargs)
        if kwargs:
            self._buttons()
        return result

    def index(self, child):
        return self.notebook.index(child)

    def _buttons(self):
        pages = self.tabs()
        for key in tuple(self.buttons):
            if key not in pages:
                self.buttons.pop(key).destroy()
        for key in pages:
            if key not in self.buttons:
                self.buttons[key] = ttk.Button(self.bar, command=lambda page=key: self.select(page), takefocus=True)
        self.columns = 0
        self._changed()
        self._layout()

    def _changed(self, _event=None):
        selected = self.select()
        for page, button in self.buttons.items():
            text = self.notebook.tab(page, "text")
            button.configure(text=text, style="Selected.Section.TButton" if page == selected else "Section.TButton")
        self.description.set(self.descriptions.get(selected, ""))
        if self.description.get():
            if not self.caption.winfo_manager():
                self.caption.pack(fill="x", pady=(0, 10), before=self.notebook)
        else:
            self.caption.pack_forget()
        self.event_generate("<<NotebookTabChanged>>", when="tail")

    def _layout(self, _event=None):
        pages = self.tabs()
        if not pages:
            return
        width = max(1, self.bar.winfo_width()-8)
        minimum = max(140, *(button.winfo_reqwidth()+8 for button in self.buttons.values()))
        columns = max(1, min(len(pages), width//minimum))
        if columns != self.columns:
            for button in self.buttons.values():
                button.grid_forget()
            for column in range(max(self.grid_columns, len(pages))):
                self.bar.columnconfigure(column, weight=0, minsize=0)
            for column in range(columns):
                self.bar.columnconfigure(column, weight=1, uniform="section")
            for index, page in enumerate(pages):
                self.buttons[page].grid(row=index//columns, column=index%columns, sticky="ew", padx=2, pady=2)
            self.columns = columns
            self.grid_columns = columns
        self.caption.configure(wraplength=max(160, width))


class ScrollForm(ttk.Frame):
    """A form that scrolls with the pointer over any of its controls."""
    def __init__(self, parent, width=310):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, width=width, height=1, highlightthickness=0, yscrollincrement=24)
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.body = ttk.Frame(self.canvas, padding=(0, 0, 10, 0))
        self.window = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._content)
        self.canvas.bind("<Configure>", self._resize)
        # A private bindtag makes wheel events work over entries and selectors,
        # without globally capturing scrolling elsewhere in the application.
        self.wheel_tag = f"ScrollForm{id(self)}"
        for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            self.bind_class(self.wheel_tag, sequence, self._wheel)
        self.bind("<Destroy>", self._destroy)

    def _destroy(self, event):
        if event.widget is self:
            for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                self.unbind_class(self.wheel_tag, sequence)

    def _content(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox(self.window))
        self._tag(self)

    def _tag(self, widget):
        tags = widget.bindtags()
        if self.wheel_tag not in tags:
            widget.bindtags((tags[0], self.wheel_tag, *tags[1:]))
        for child in widget.winfo_children():
            self._tag(child)

    def _resize(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)

    def _wheel(self, event):
        direction = -1 if getattr(event, "num", 0) == 4 else 1 if getattr(event, "num", 0) == 5 else 0
        if not direction:
            delta = getattr(event, "delta", 0)
            direction = -int(math.copysign(max(1, abs(delta)//120), delta)) if delta else 0
        if self.canvas.yview() != (0., 1.):
            self.canvas.yview_scroll(direction, "units")
        return "break"
