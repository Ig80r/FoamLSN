"""Undo semantics for object edits, mouse drags and assembly transactions."""
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from foamstudio.assembly_ui import AssemblyEditor
from foamstudio.backend import OpenFoam
from foamstudio.geometry import Part,Solid
from foamstudio.history import UndoHistory
from foamstudio.project import Project,Box
from foamstudio.ui import Studio


class HistoryTests(unittest.TestCase):
    def test_history_is_bounded_and_ignores_noops(self):
        h=UndoHistory(3)
        self.assertFalse(h.record((1,),(1,)))
        for i in range(5):h.record((i,),(i+1,))
        self.assertEqual([h.pop(),h.pop(),h.pop(),h.pop()],[(4,),(3,),(2,),None])

    def test_snapshots_are_not_changed_by_later_mutation(self):
        h=UndoHistory();old={"objects":[1]};h.record(old,{"objects":[2]})
        old["objects"].append(3)
        self.assertEqual(h.pop(),{"objects":[1]})


class UndoWidgetTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.root.geometry("1000x740+5000+5000")
        def close():
            for job in self.root.tk.call("after","info"):self.root.after_cancel(job)
            self.root.destroy()
        self.addCleanup(close)
        workspace=Path("workspace");workspace.mkdir(exist_ok=True)
        self.temp=TemporaryDirectory(dir=workspace);self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name).resolve()
        self.project=Project("Undo",Box(1,1,.1),solids=(Solid("rectangle","Plate",.5,.5,.05,.2,.1,.1),))
        self.app=Studio(self.root,OpenFoam(),self.path/"ui")
        file=self.path/"case.foamstudio.json";self.project.save(file)
        self.app._load(file);self.app._refresh_preview()
        self.app._show_solids(0)
        self.app.undo_history.clear()

    def test_mouse_drag_is_one_undo_and_keeps_physics_fields(self):
        original=self.app.solids
        self.app.form["inlet_speed"][0].set("9.9")
        for step in range(12):self.app._transform_solid(0,replace(original[0],x=.5+step*.005))
        self.app._finish_solid_drag()
        self.assertEqual(len(self.app.undo_history.states),1)
        self.app.undo_geometry()
        self.assertEqual(self.app.solids,original)
        self.assertEqual(self.app.form["inlet_speed"][0].get(),"9.9")

    def test_remove_and_new_project_clear_history(self):
        self.app.remove_solid();self.assertFalse(self.app.solids)
        self.app.undo_geometry();self.assertEqual(self.app.solids,self.project.solids)
        self.app.remove_solid()
        other=self.path/"other.foamstudio.json";replace(self.project,name="Other").save(other)
        self.app._load(other)
        self.assertFalse(self.app.undo_history.states)

    def test_numeric_geometry_change_is_restored(self):
        self.app._begin_geometry_field()
        self.app.form["length"][0].set("1.7")
        self.app._finish_geometry_field()
        self.app.undo_geometry()
        self.assertEqual(float(self.app.form["length"][0].get()),1.)

    def assembly(self):
        parts=(Part(Solid("rectangle","Fluid",.5,.5,.05,1,1,.1)),
               Part(Solid("rectangle","Obstacle",.5,.5,.05,.2,.1,.1),"obstacle"))
        return AssemblyEditor(self.root,replace(self.project,parts=parts),True,lambda _:None,lambda _:None)

    def test_assembly_add_duplicate_remove_and_rotation_can_be_undone(self):
        editor=self.assembly();original=tuple(editor.parts)
        editor._add();self.assertEqual(len(editor.parts),3)
        editor.undo_geometry();self.assertEqual(tuple(editor.parts),original)
        editor._refresh((1,));editor._rotate(30)
        self.assertEqual(editor.parts[1].shape.angle,30)
        editor.undo_geometry();self.assertEqual(tuple(editor.parts),original)
        editor._refresh((1,));editor._duplicate();self.assertEqual(len(editor.parts),3)
        editor.undo_geometry();self.assertEqual(tuple(editor.parts),original)
        editor._refresh((1,));editor._remove();self.assertEqual(len(editor.parts),1)
        editor.undo_geometry();self.assertEqual(tuple(editor.parts),original)
        editor.window.destroy()

    def test_assembly_multiple_motion_events_are_one_action(self):
        editor=self.assembly();editor._refresh((1,));original=tuple(editor.parts)
        for step in range(10):editor._transform(1,replace(original[1].shape,b=.1+step*.003))
        editor._finish_drag()
        self.assertEqual(len(editor.undo_history.states),1)
        editor.undo_geometry();self.assertEqual(tuple(editor.parts),original)
        editor.window.destroy()


if __name__=="__main__":unittest.main()
