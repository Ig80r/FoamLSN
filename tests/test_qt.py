"""Qt comparison runs in a separate process so legacy Tk tests stay isolated."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest


@unittest.skipUnless(
    importlib.util.find_spec("PySide6"),
    "Requires PySide6",
)
class QtIntegration(unittest.TestCase):
    def test_workspace(self):
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--exercise"],
            cwd=Path(__file__).resolve().parents[1],
            check=True,
            timeout=100,
        )


def exercise():
    class RejectTk:
        def find_spec(self, fullname, path=None, target=None):
            if fullname.split(".")[0] in ("tkinter", "_tkinter"):
                raise AssertionError(fullname)

    assert not {"tkinter", "_tkinter"}.intersection(sys.modules)
    sys.meta_path.insert(0, RejectTk())
    if os.name != "nt" and not os.getenv("DISPLAY"):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import tempfile
    import time
    import traceback
    from PySide6.QtWidgets import QApplication, QPushButton, QTabWidget
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    import main_qt
    from ui_qt.bridge import create, OpenFoam
    from foamstudio.project import Project
    from foamstudio.result_style import settings
    from ui_qt.jobs import Job

    app = QApplication([])
    errors = []

    def record(*exc):
        traceback.print_exception(*exc)
        errors.append(exc)

    sys.excepthook = record
    with tempfile.TemporaryDirectory() as directory:
        w = create(OpenFoam(), Path(directory))
        s = w.s

        w.move(5000, 5000)
        w.show()

        def tick():
            QTest.qWait(130)
            app.processEvents()
            assert not errors

        tick()
        g = w.stack.currentWidget()
        assert w.log.isHidden() and not g.form.isEnabled()
        assert len(w.menu.actions()) == 6 and len(w.rail_buttons) == 5
        path = Path(directory) / "Canal.foamstudio.json"
        Project("Canal").save(path)
        s._load(path)
        tick()
        assert g.form.isEnabled()
        view = g.controls.node(s.viewport)
        assert not view.frame.isNull()
        from PySide6.QtWidgets import QSlider

        assert isinstance(g.controls.node(s.mesh_cut), QSlider)
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QWheelEvent
        from PySide6.QtWidgets import QScrollArea
        from ui_qt.forms import UnitInput

        def wheel(widget, delta):
            pos = widget.rect().center()
            event = QWheelEvent(
                pos,
                widget.mapToGlobal(pos),
                QPoint(),
                QPoint(0, delta),
                Qt.NoButton,
                Qt.NoModifier,
                Qt.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(widget, event)
            tick()

        assert all(not b.icon().isNull() for b in w.rail_buttons.values())
        assert len(g.form.findChildren(UnitInput)) == 3
        original = w.size()
        w.resize(1140, 600)
        for page, model in ((s.geometry, s.viewport), (s.quality, s.mesh_viewport)):
            w.select(str(page))
            tick()
            stage = w.stack.currentWidget()
            canvas = stage.controls.node(model)
            scale = model.camera.scale
            wheel(canvas, 120)
            assert model.camera.scale > scale
            wheel(canvas, -120)
            area = stage.widget(0).findChild(QScrollArea)
            scroll = area.verticalScrollBar()
            scroll.setValue(0)
            wheel(area.viewport(), -120)
            assert scroll.value() > 0
            scroll.setValue(0)
        w.resize(original)
        w.select(str(s.geometry))
        tick()
        g.controls.node(s.cad_tools[0]).click()
        tick()
        QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, view.rect().center())
        tick()
        assert len(s.viewport.draft.points) == 1
        s.cancel_drawing()
        for fn in [
            s.add_solid,
            s.add_region,
            s.open_assembly,
            s._model_guide,
            s.field_viewer._edit_streamlines,
            lambda: settings(s.field_viewer),
            s.fluid_button.invoke,
            s._edit_dem_settings,
            s._edit_dem_layout,
            s.export_geometry_dialog,
        ]:
            fn()
            tick()
            assert w.dialogs.opened
            for t, (dialog, c) in list(w.dialogs.opened.items()):
                for tabs in dialog.findChildren(QTabWidget):
                    for index in range(tabs.count()):
                        tabs.setCurrentIndex(index)
                        tick()
                if fn == s.add_solid:
                    next(b for b in dialog.findChildren(QPushButton) if b.text() == "Aplicar").click()
                    assert len(s.solids) == 1
                else:
                    dialog.reject()
            tick()
        s.undo_geometry()
        tick()
        assert not s.solids
        for page in s.navigation:
            w.select(page)
            tick()
            assert w.active == page
        # Run a real user-script process, checking output before completion.
        from ui_qt.model import filedialog
        from unittest.mock import patch

        script = Path(directory) / "script.py"
        script.write_text(
            "import time\ndef build(project):\n    print('etapa intermediária')\n    time.sleep(1)\n    return project\n",
            encoding="utf8",
        )
        with patch.object(filedialog, "askopenfilename", return_value=str(script)):
            s.apply_geometry_script()
        deadline = time.monotonic() + 12
        streamed = False
        while s.worker and time.monotonic() < deadline:
            tick()
            if s.worker and "etapa intermediária" in w.log.toPlainText():
                streamed = True
        assert streamed and not s.worker, w.log.toPlainText()
        assert not w.log.isHidden()
        w.toggle_log()
        assert w.log.isHidden()

        def check_mode(key, title, color):
            assert w.theme == key and w.mode.currentText() == title
            assert w.state.text().startswith(title + " · ")
            assert color in app.styleSheet()
            assert not w.logo.pixmap().isNull()

        check_mode("cfd", "CFD", "#34B57E")
        from ui_qt.bridge import populate
        from PySide6.QtWidgets import QMenu

        menu = QMenu(w)

        def choose(section, option):
            populate(menu, s.menus["Exibir"], w)
            submenu = next(a.menu() for a in menu.actions() if a.text() == section)
            next(a for a in submenu.actions() if a.text() == option).trigger()
            tick()

        choose("Tema da interface", "Claro suave")
        assert not w.dark and not s.viewport.dark and "#D7E0DD" in app.styleSheet()
        choose("Fundo da visualização", "Escuro")
        assert not w.dark and s.viewport.dark and s.mesh_viewport.dark and s.field_viewer.dark
        w.mode.activated.emit(1)
        assert "#E0DAD2" in app.styleSheet() and s.viewport.dark
        choose("Fundo da visualização", "Seguir tema da interface")
        assert not s.viewport.dark
        choose("Tema da interface", "Escuro")
        assert w.dark and s.viewport.dark
        check_mode("cfd_dem", "CFD-DEM", "#D9943A")
        w.select(str(s.physics))
        tick()
        for tab in s.physics_tabs.tabs():
            s.physics_tabs.select(tab)
            tick()
        editor = s.insertion_panel
        s.physics_tabs.select(editor)
        tick()
        preview = editor.view.control
        assert preview.isVisible() and not preview.frame.isNull()
        scale = editor.view.camera.scale
        wheel(preview, 120)
        assert editor.view.camera.scale > scale
        wheel(preview, -120)
        w.switch("demo")
        check_mode("cfd_dem", "CFD-DEM", "#D9943A")
        tick()
        w.switch("cfd")
        check_mode("cfd", "CFD", "#34B57E")
        w.select(str(s.geometry))
        tick()
        if os.environ.get("FOAMLSN_TEST_QT_SOLVER") == "1":
            s._load(path)
            tick()
            for action in (s.generate, s.simulate):
                s.form["iterations"][0].set("5")
                action()
                assert isinstance(s.worker, Job)
                deadline = time.monotonic() + 35
                while s.worker and time.monotonic() < deadline:
                    tick()
                assert not s.worker and not w.log.isHidden(), s.status.get()
                assert s.mesh_approved, w.log.toPlainText()[-500:]
            tick()
            assert s.field_viewer.frames, s.status.get()
            w.show_log()
            w.console_tabs[1].click()
            assert "Resíduos iniciais" in w.residuals.toPlainText()
            w.console_tabs[2].click()
            assert "controlDict" in w.dictionaries.toPlainText()
            w.console_tabs[0].click()
            assert "Tema claro suave" in w.log.toPlainText()
            from foamstudio.result_png import capture

            result = s.field_viewer
            result.glyphs.set(True)
            result.refresh()
            tick()
            assert result.glyph_data
            image = capture(result)
            png = Path(directory) / "campo.png"
            image.write(png, format="png")
            assert png.read_bytes().startswith(b"\x89PNG") and png.stat().st_size > 1000
            # Cancellation benefits from exercising the same real async queue.
            s.generate()
            assert isinstance(s.worker, Job)
            w.cancel.click()
            assert s.cancel.is_set()
            deadline = time.monotonic() + 20
            while s.worker and time.monotonic() < deadline:
                tick()
            assert not s.worker
        w.timer.stop()
        s.root.destroy()
        assert not errors
        assert not {"tkinter", "_tkinter"}.intersection(sys.modules)
    print("Qt integration OK")


if __name__ == "__main__":
    if "--exercise" in sys.argv:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        exercise()
    else:
        unittest.main()
