import ctypes as ct
import math
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from foamstudio.analysis_views import FieldViewer
from foamstudio.field_data import FittedMesh
from foamstudio.geometry import Solid
from foamstudio.project import Project, Box
from foamstudio.planar_view import field_surface
from foamstudio.viewport import Viewport
from foamstudio.volume_view import Surface, VolumeMesh, VolumeView


def tetrahedron():
    mesh=VolumeMesh.__new__(VolumeMesh)
    mesh.points=((0,0,0),(1,0,0),(0,1,0),(0,0,1))
    mesh.faces=((0,2,1),(0,1,3),(1,2,3),(2,0,3))
    mesh.owners=(0,0,0,0);mesh.neighbours=();mesh.count=1
    mesh.low=(0,0,0);mesh.high=(1,1,1)
    return mesh


def area(surface,axis):
    u,v=[k for k in range(3) if k!=axis]
    return sum(abs((b[u]-a[u])*(c[v]-a[v])-(b[v]-a[v])*(c[u]-a[u]))/2
               for face in surface.triangles for a,b,c in [tuple(surface.points[i] for i in face)])


class SectionTests(unittest.TestCase):
    def test_native_cut_preserves_area_cell_ids_and_cached_positions(self):
        mesh=tetrahedron()
        if mesh.fast_slicer is None:self.skipTest('Native slicer unavailable')
        for axis in range(3):
            for fraction in (.13,.5,.87):
                cut=mesh.slice(axis,fraction)
                self.assertAlmostEqual(area(cut,axis),area(mesh._slice_generic(axis,fraction),axis),places=12)
                self.assertEqual(set(cut.labels),{0})
                self.assertEqual(len(cut.outlines),3)
                self.assertIs(cut,mesh.slice(axis,fraction))
        self.assertLessEqual(len(mesh._slice_cache),4)

    def test_quad_section_and_global_ids_across_adjacent_tets(self):
        mesh=tetrahedron()
        mesh.points=((0,0,0),(1,0,0),(0,1,1),(1,1,1),(0,2,0))
        mesh.faces=((1,2,3),(0,2,1),(0,1,3),(2,0,3),(4,3,2),(4,2,1),(4,1,3))
        mesh.owners=(0,0,0,0,1,1,1);mesh.neighbours=(1,);mesh.count=2;mesh.high=(1,2,1)
        if mesh.fast_slicer is None:self.skipTest('Native slicer unavailable')
        cut=mesh.slice(0,.5)
        self.assertEqual(set(cut.labels),{0,1})
        self.assertAlmostEqual(area(cut,0),area(mesh._slice_generic(0,.5),0),places=12)
        self.assertEqual(len(cut.triangles),4)

    def test_polyhedra_keep_generic_slicer_and_invalid_cuts_are_rejected(self):
        mesh=tetrahedron();mesh.faces=((0,1,2,3),)
        self.assertIsNone(mesh.fast_slicer)
        expected=Surface((),(),())
        with patch.object(mesh,'_slice_generic',return_value=expected) as slicer:
            self.assertIs(mesh.slice(1,.4),expected);slicer.assert_called_once()
        for axis,value in ((3,.5),(0,-.1),(0,float('nan'))):
            with self.assertRaises(ValueError):mesh.slice(axis,value)

    def test_concave_planar_polygon_keeps_reentrant_obstacle_open(self):
        polygon=((0,0),(2,0),(2,1),(1,1),(1,2),(0,2))
        surface=field_surface(FittedMesh((0,0,0),(2,2,1),(polygon,polygon[::-1])))
        self.assertAlmostEqual(area(surface,2),6)
        self.assertEqual(set(surface.labels),{0,1})
        for face in surface.triangles:
            center=tuple(sum(surface.points[i][k] for i in face)/3 for k in (0,1))
            self.assertFalse(center[0]>1 and center[1]>1)


class HardwareTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.root.geometry('1100x720+5000+5000')
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for job in self.root.tk.call('after','info'):
            self.root.tk.call('after','cancel',job)
        self.root.destroy()

    def gpu(self,view):
        gpu=getattr(view,'gpu',None)
        if gpu is None:self.skipTest(getattr(view,'gpu_error','OpenGL unavailable'))
        return gpu

    def test_world_lines_behind_an_obstacle_are_occluded(self):
        view=VolumeView(self.root);view.pack(fill='both',expand=True);self.root.update()
        view.bounds=((-1,-1,-1),(1,1,1));view.angle=0;view.elevation=math.pi/2;view.shaded=False
        view.surface=Surface(((-.8,-.8,0),(.8,-.8,0),(0,.8,0)),((0,1,2),),(0,))
        view.colors=bytes((255,128,0))
        for z,hidden in ((-.3,True),(.3,False)):
            view.context_lines=(((-.4,0,z),(.4,0,z)),);view.redraw();self.root.update_idletasks()
            gpu=self.gpu(view);gpu.glReadBuffer(0x0404);gpu.glPixelStorei(0x0d05,1)
            pixels=(ct.c_ubyte*27)()
            gpu.glReadPixels(view.winfo_width()//2-1,view.winfo_height()//2-1,3,3,0x1907,0x1401,pixels)
            rgb=list(zip(pixels[::3],pixels[1::3],pixels[2::3]))
            self.assertEqual(any(g>r for r,g,b in rgb),not hidden)
        self.assertEqual(view.at(view.winfo_width()//2,view.winfo_height()//2),0)

    def test_planar_editing_and_large_mesh_use_gpu_and_keep_handles(self):
        view=Viewport(self.root,show_grid=True,on_select=lambda _:None,on_transform=lambda *args:None)
        view.pack(fill='both',expand=True);self.root.update()
        view.project=Project('2D GPU',Box(1,1,.1,True),solids=(Solid('rectangle','Box',.5,.5,0,.1,.12),))
        view.selected_solid=0;view.manipulation_enabled=True
        view.fitted_lines=tuple(((i/20000,0),(i/20000,1)) for i in range(20000))
        from dataclasses import replace
        view.project=replace(view.project,mesh=replace(view.project.mesh,method='gmsh'))
        view.redraw();self.root.update_idletasks();gpu=self.gpu(view)
        self.assertTrue(gpu.visible);self.assertEqual(set(view.axis_handles),{0,1})
        self.assertIsNotNone(view.rotation_handle)
        self.assertLess(len(view.find_all()),500)
        cached=next(tag for paths,tag in gpu.line_cache.values() if len(paths)==20000)
        view.camera.pan(10,15);view.redraw()
        self.assertIn(cached,[tag for _,tag in gpu.line_cache.values()])

    def test_planar_fields_keep_cell_picking_and_cached_mesh_on_pan(self):
        viewer=FieldViewer(self.root);viewer.pack(fill='both',expand=True);self.root.update()
        viewer.grid=FittedMesh((0,0,0),(2,1,.1),(((0,0),(1,0),(1,1),(0,1)),((1,0),(2,0),(2,1),(1,1))))
        viewer.values=[2.,7.];viewer.edges.set(True);viewer.redraw();self.root.update_idletasks()
        gpu=self.gpu(viewer.canvas);compiled=gpu.normal_list
        left,top,right,bottom=viewer.bounds
        x,y=round(left+(right-left)*.75),round((top+bottom)/2)
        self.assertEqual(gpu.pick(x,y),1)
        viewer.read_cursor(SimpleNamespace(x=x,y=y));viewer.redraw()
        self.assertIn('Célula 2',viewer._probe_text)
        viewer.camera.pan(12,8);viewer.redraw()
        self.assertEqual(gpu.normal_list,compiled)
        self.assertEqual(gpu.pick(x+12,y+8),1)
        viewer.values=None;viewer.redraw();self.assertFalse(gpu.visible)


if __name__=='__main__':unittest.main()
