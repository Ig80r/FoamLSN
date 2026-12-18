"""Hardware rendering, picking and event routing in the actual Tk widgets."""
import math
import os
import tkinter as tk
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from foamstudio.geometry import Solid
from foamstudio.gpu_view import OpenGLView, try_gpu
from foamstudio.project import Box,Project
from foamstudio.viewport import Viewport
from foamstudio.volume_view import Surface,VolumeView


class RendererSelectionTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "WGL is only available on Windows")
    def test_default_initializes_opengl_once_for_each_view(self):
        canvas = SimpleNamespace()
        with patch.dict(os.environ), patch("foamstudio.gpu_view.OpenGLView") as opengl:
            os.environ.pop("FOAMLSN_RENDERER", None)
            self.assertIs(try_gpu(canvas), opengl.return_value)
            self.assertIs(try_gpu(canvas), opengl.return_value)
        opengl.assert_called_once_with(canvas)

    def test_edges_only_scene_clears_old_triangles_without_submitting_empty_arrays(self):
        view = OpenGLView.__new__(OpenGLView)
        view.scene_key = None
        view.normal_list, view.pick_list = 7, 8
        view.glDeleteLists = Mock()
        view.glEnableClientState = Mock()
        view.glDrawArrays = Mock()
        surface = Surface((), (), ())

        view._compile(surface, b"")
        view._compile(surface, b"")

        self.assertEqual(view.glDeleteLists.call_args_list, [call(7, 1), call(8, 1)])
        self.assertEqual((view.normal_list, view.pick_list), (0, 0))
        view.glEnableClientState.assert_not_called()
        view.glDrawArrays.assert_not_called()

    def test_compile_reuses_pick_list_when_only_colors_change(self):
        view = OpenGLView.__new__(OpenGLView)
        view.scene_key = None
        view.normal_list, view.pick_list = 0, 0
        next_tag = iter((11, 12, 13))
        view.glGenLists = Mock(side_effect=lambda _: next(next_tag))
        view.glDeleteLists = Mock()
        view.glNewList = Mock()
        view.glEndList = Mock()
        view.glEnableClientState = Mock()
        view.glDisableClientState = Mock()
        view.glVertexPointer = Mock()
        view.glNormalPointer = Mock()
        view.glColorPointer = Mock()
        view.glDrawArrays = Mock()
        surface = Surface(((0, 0, 0), (1, 0, 0), (0, 1, 0)), ((0, 1, 2),), (0,))

        view._compile(surface, b"\xff\x00\x00")
        self.assertEqual((view.normal_list, view.pick_list), (11, 12))

        view._compile(surface, b"\x00\xff\x00")
        self.assertEqual((view.normal_list, view.pick_list), (13, 12))
        view.glDeleteLists.assert_called_once_with(11, 1)

    def test_world_lines_reuses_display_list_across_identical_tuples(self):
        view = OpenGLView.__new__(OpenGLView)
        view.line_cache = {}
        view.line_id_cache = {}
        view._color = Mock()
        view.glEnable = Mock()
        view.glDisable = Mock()
        view.glDepthMask = Mock()
        view.glLineWidth = Mock()
        view.glGenLists = Mock(return_value=21)
        view.glDeleteLists = Mock()
        view.glEnableClientState = Mock()
        view.glDisableClientState = Mock()
        view.glVertexPointer = Mock()
        view.glNewList = Mock()
        view.glEndList = Mock()
        view.glDrawArrays = Mock()
        view.glCallList = Mock()

        first_paths = (((0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),)
        second_paths = tuple(list(first_paths))
        self.assertIsNot(first_paths, second_paths)

        view.world_lines([(first_paths, "#ffffff", 1)])
        view.world_lines([(second_paths, "#ffffff", 1)])

        view.glGenLists.assert_called_once_with(1)
        view.glDeleteLists.assert_not_called()
        self.assertEqual(view.glCallList.call_args_list, [call(21), call(21)])


class GPUViewTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.root.geometry("640x480+5000+5000");self.addCleanup(self.root.destroy)
        self.picks=[]
        self.view=VolumeView(self.root,picked=lambda i,e:self.picks.append(i))
        self.view.pack(fill="both",expand=True);self.root.update()
        self.view.bounds=((-1,-1,-1),(1,1,1))
        self.view.surface=Surface(((-.5,-.5,0),(.5,-.5,0),(0,.5,0)),((0,1,2),),(5,))
        self.view.colors=bytes((255,128,0))*6
        self.view.angle=0;self.view.elevation=math.pi/2

    def gpu(self):
        self.view.redraw();self.root.update()
        gpu=getattr(self.view,"gpu",None)
        if gpu is None:self.skipTest(getattr(self.view,"gpu_error","GPU unavailable"))
        return gpu

    def test_hardware_picking_keeps_global_patch_ids_and_camera(self):
        gpu=self.gpu();w,h=self.view.winfo_width(),self.view.winfo_height()
        self.assertNotIn("gdi generic",gpu.info.lower())
        self.assertEqual(self.view.at(w//2,h//2),5)
        self.assertEqual(self.view.at(0,0),-1)
        compiled=gpu.normal_list
        self.view.camera.pan(120,0);self.view.redraw()
        self.assertEqual(gpu.normal_list,compiled)
        self.assertEqual(self.view.at(w//2+120,h//2),5)
        self.assertEqual(self.view.at(w//2,h//2),-1)

    def test_gpu_child_mouse_events_reach_boundary_selection(self):
        gpu=self.gpu();x,y=self.view.winfo_width()//2,self.view.winfo_height()//2
        gpu.frame.event_generate("<ButtonPress-1>",x=x,y=y)
        gpu.frame.event_generate("<ButtonRelease-1>",x=x,y=y)
        self.root.update()
        self.assertEqual(self.picks,[5])

    def test_exposed_gpu_window_presents_again_without_mouse_input(self):
        gpu = self.gpu()
        finished = tk.BooleanVar(self.root)
        self.root.after(60, finished.set, True)
        self.root.wait_variable(finished)
        with patch.object(gpu, "present", wraps=gpu.present) as present:
            gpu.frame.event_generate("<Expose>")
            self.root.after(60, finished.set, False)
            self.root.wait_variable(finished)
            present.assert_called()

    def test_cpu_mode_still_renders_without_an_opengl_child(self):
        with patch.dict(os.environ,{"FOAMLSN_RENDERER":"cpu"}):
            self.view.redraw()
        self.assertIsNone(getattr(self.view,"gpu",None))
        self.assertEqual(self.view.at(self.view.winfo_width()//2,self.view.winfo_height()//2),5)

    def test_hidden_empty_view_hides_hardware_surface(self):
        gpu=self.gpu();self.view.surface=None;self.view.redraw();self.root.update()
        self.assertFalse(gpu.visible)
        self.assertEqual(self.view.at(100,100),-1)


class GPUGeometryTests(unittest.TestCase):
    def test_dimension_handles_work_through_the_gpu_window(self):
        try:root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.addCleanup(root.destroy);root.geometry("700x520+5000+5000")
        callbacks=[]
        def transform(index,shape):
            view.project=replace(view.project,solids=(shape,));view.schedule()
        view=Viewport(root,show_grid=False,on_select=lambda _:None,on_transform=transform,
                      on_release=lambda:callbacks.append("released"))
        view.pack(fill="both",expand=True);root.update()
        view.project=Project("GPU editing",Box(1,1,1,False),solids=(Solid("sphere","Ball",.5,.5,.5,.1),))
        view.selected_solid=0;view.manipulation_enabled=True;view.redraw();root.update()
        gpu=getattr(view,"gpu",None)
        if gpu is None:self.skipTest(getattr(view,"gpu_error","GPU unavailable"))
        point,vector=view.axis_handles[0]
        gpu.frame.event_generate("<ButtonPress-1>",x=round(point[0]),y=round(point[1]))
        gpu.frame.event_generate("<B1-Motion>",x=round(point[0]+.04*vector[0]),y=round(point[1]+.04*vector[1]),state=0x100)
        root.update()
        gpu.frame.event_generate("<ButtonRelease-1>",x=round(point[0]+.04*vector[0]),y=round(point[1]+.04*vector[1]))
        self.assertEqual(view.project.solids[0].kind,"ellipsoid")
        self.assertAlmostEqual(view.project.solids[0].a,.14,delta=.003)
        self.assertEqual(callbacks,["released"])


if __name__=="__main__":unittest.main()
