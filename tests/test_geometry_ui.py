"""Exercise the actual viewport handles without injecting desktop input."""
import math
import tkinter as tk
import unittest
from dataclasses import replace
from types import SimpleNamespace

from foamstudio.geometry import Solid
from foamstudio.project import Project,Box
from foamstudio.viewport import Viewport


class ViewportMouseTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.root.geometry("800x600+5000+5000")
        self.addCleanup(self.root.destroy)
        self.events=[]
        self.view=Viewport(self.root,show_grid=False,on_select=lambda _:None,
                           on_transform=self.transform,on_release=lambda:self.events.append("released"))
        self.view.pack(fill="both",expand=True)
        self.root.update()
        shape=Solid("rectangle","Plate",.5,.5,.025,.3,.2,.05,angle=25)
        self.view.project=Project("Mouse",Box(1,1,.05),solids=(shape,))
        self.view.selected_solid=0
        self.view.manipulation_enabled=True
        self.view.redraw()

    def transform(self,index,candidate):
        self.view.project=replace(self.view.project,solids=(candidate,))
        self.view.schedule()

    def drag_axis(self,axis,metres):
        point,vector=self.view.axis_handles[axis]
        event=SimpleNamespace(x=point[0],y=point[1],state=0)
        self.view._begin(event)
        end=SimpleNamespace(x=point[0]+metres*vector[0],y=point[1]+metres*vector[1],state=0)
        self.view._orbit(end)
        self.root.update()
        self.view._release(end)

    def test_x_mouse_handle_changes_only_width_of_rotated_object(self):
        before=self.view.project.solids[0]
        self.drag_axis(0,.04)
        after=self.view.project.solids[0]
        self.assertAlmostEqual(after.a,before.a+.08)
        self.assertEqual((after.b,after.x,after.y,after.angle),(before.b,before.x,before.y,before.angle))
        self.assertEqual(self.events,["released"])

    def test_y_mouse_handle_can_shrink_without_changing_width(self):
        before=self.view.project.solids[0]
        self.drag_axis(1,-.03)
        after=self.view.project.solids[0]
        self.assertAlmostEqual(after.b,before.b-.06)
        self.assertEqual(after.a,before.a)

    def test_circle_axis_drag_creates_an_editable_ellipse(self):
        self.view.project=replace(self.view.project,solids=(Solid("circle","Disc",.5,.5,.025,.1),))
        self.view.redraw()
        self.drag_axis(0,.04)
        after=self.view.project.solids[0]
        self.assertEqual(after.kind,"ellipse")
        self.assertAlmostEqual(after.a,.14)
        self.assertAlmostEqual(after.b,.1)


if __name__=="__main__":
    unittest.main()
