"""The desktop entry point selects the presentation before loading controllers."""
import foamstudio

QT = getattr(foamstudio, "_qt_frontend", False)
LIGHT_CANVAS = "#DFE5E2" if QT else "#F5F5EF"
if QT:
    from ui_qt import model as ttk, widgets
    from ui_qt.model import ScrollForm, SectionTabs, filedialog, messagebox, simpledialog, colorchooser

    WidgetError = RuntimeError
else:
    import tkinter as widgets
    from tkinter import ttk, filedialog, messagebox, simpledialog, colorchooser
    from .ui_sections import ScrollForm, SectionTabs

    WidgetError = widgets.TclError
