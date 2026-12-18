import unittest
import tkinter as tk
from types import SimpleNamespace
from dataclasses import replace
from tempfile import TemporaryDirectory
from pathlib import Path
from foamstudio.analysis_views import FieldViewer, Grid
from foamstudio.result_style import Style, palette_index
from foamstudio.result_png import capture
from foamstudio.volume_view import Surface
from foamstudio.boundary_view import planar_boundaries
from foamstudio.project import Project, Box
from foamstudio.geometry import Solid, BoundaryRoles


class Geometry(unittest.TestCase):
    def test_periodic_arcs_are_joined_without_connecting_opposite_edges(self):
        project = Project("test",Box(1,1,.1),solids=(Solid("circle","A",.5,0,.05,.2),),
                          boundaries=BoundaryRoles().update(2,"cyclic"))
        arcs = [path for key,_,_,path in planar_boundaries(project) if key[0]=="solid"]
        self.assertTrue(2 <= len(arcs) <= 4)
        self.assertTrue(all(max(y for x,y in path)-min(y for x,y in path) < .21 for path in arcs))

    def test_palette(self):
        self.assertEqual([palette_index(x,0,1) for x in (-1,.5,3)], [0,128,255])
        self.assertEqual(palette_index(0,0,0),128)


class ResultImage(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        self.root.geometry("940x640+0+0")
        v = self.viewer = FieldViewer(self.root)
        v.pack(fill="both",expand=True)
        self.root.update()
        v.grid = Grid((2,1,1),(0,0,0),(2,1,.1),(0,1),2,((0,1,2),(0,1),(0,.1)))
        v.values = [1., 2.]
        v.fields = SimpleNamespace(read=lambda *args, **kw: [(1.,0.,0.), (0.,1.,0.)])
        v.glyphs.set(True)
        v.style_options = Style(background="#102030",position="Inferior",arrow="#ff0000")

    def test_png(self):
        v = self.viewer
        v._planar_vectors()
        image = capture(v)
        if getattr(v.canvas, "gpu", None):
            self.assertLess(len(v.canvas.find_all()), 120)
            x,y = v.glyph_data[0][:2]
            left,top,right,bottom = v.bounds
            px,py = round(left+x*(right-left)/2),round(bottom-y*(bottom-top))
            self.assertIn((255,0,0),[image.get(px,py+k) for k in (-1,0,1)])
        else:
            self.assertTrue(v.canvas.find_withtag("glyph"))
        self.assertTrue(v.canvas.find_withtag("legend"))
        self.assertEqual(image.get(2,2),(16,32,48))
        self.assertNotEqual(image.get(image.width()//2-5,image.height()//2),(16,32,48))
        with TemporaryDirectory() as directory:
            path = Path(directory)/"field.png"
            image.write(str(path),format="png")
            self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        v.style_options = replace(v.style_options,position="Oculta")
        v.redraw()
        self.assertFalse(v.canvas.find_withtag("legend"))

    def test_cut(self):
        v = self.viewer
        surface = Surface(((0,0,.5),(1,0,.5),(0,1,.5)),((0,1,2),),(0,))
        v.grid = SimpleNamespace(count=2, slice=lambda *args:surface)
        v.volume.bounds = ((0,0,0),(1,1,1))
        v._set_volume_mode(True)
        v.section_kind.set("Corte Z")
        v._volume_section_mode()
        self.root.update()
        image = capture(v)
        self.assertTrue(v.volume.glyph_data)
        if not getattr(v.volume,"gpu",None):
            self.assertTrue(v.volume.find_withtag("glyph"))
        self.assertEqual(image.get(2,2),(16,32,48))

class GeometryInstances(unittest.TestCase):
    def test_translation_reuses_shape_and_preserves_picking(self):
        from foamstudio.viewport import Viewport, preview_instances
        box = Box(1,1,1,False)
        left = Solid("sphere","A",.25,.5,.5,.09)
        right = replace(left, name="B", x=.75)
        scene = preview_instances(((0,(left,"#ffffff")),(1,(right,"#ffffff"))), box, frozenset(), None)
        self.assertIs(scene.rows[0][0],scene.rows[1][0])
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.geometry("700x520+5000+5000")
        view = Viewport(root,show_grid=False)
        view.pack(fill="both",expand=True)
        root.update()
        view.project = Project("3D",box,solids=(left,right))
        view.orient("XY")
        root.update()
        gpu = getattr(view,"gpu",None)
        if gpu:
            self.assertEqual(len(gpu._shape_lists),1)
            shape = next(iter(gpu._shape_lists.values()))[1]
            self.assertEqual(gpu.pick(*view.project_point((.75,.5,.5))),1)
            view.project = replace(view.project,solids=(left,replace(right,x=.5)))
            view.redraw()
            self.assertEqual(next(iter(gpu._shape_lists.values()))[1],shape)
            self.assertEqual(gpu.pick(*view.project_point((.75,.5,.5))),-1)
            self.assertEqual(gpu.pick(*view.project_point((.5,.5,.5))),1)
        else:
            self.assertEqual(len(view.objects),2)

class StreamTests(unittest.TestCase):
    def test_forward_and_backward_split_only_cyclic_seams(self):
        from foamstudio.stream_periodic import box_planes
        from foamstudio.streamlines import trace
        def locate(x,y):
            return 0 if 0 <= x < 1 and 0 <= y < 1 else None
        planes = box_planes((0,0),(1,1),(True,False))
        for direction,seed in (("forward",.9),("backward",.1)):
            lines = trace((0,0,1,1),locate,[(1,0,0)],seeds=[(seed,.5)],direction=direction,
                          max_length=.25,planes=planes)
            self.assertEqual(len(lines),2)
            self.assertAlmostEqual(lines[0][-1][0],1.)
            self.assertAlmostEqual(lines[1][0][0],0.)
            self.assertAlmostEqual(sum(path[-1][0]-path[0][0] for path in lines),.25)
        lines = trace((0,0,1,1),locate,[(0,1,0)],seeds=[(.5,.95)],direction="forward",
                      max_length=.25,planes=planes)
        self.assertEqual(len(lines),1)
        self.assertGreaterEqual(lines[0][0][1],.95)

    def test_corner_and_volume(self):
        from foamstudio.stream_periodic import advance,box_planes
        from foamstudio.volume_view import VolumeMesh
        mapped, pieces = advance((.95,.95),(1.05,1.05),box_planes((0,0),(1,1),(True,True)))
        self.assertEqual(len(pieces),2)
        for x in mapped:
            self.assertAlmostEqual(x,.05)
        mesh = SimpleNamespace(low=(0,0,0),high=(1,1,1),
                               locate=lambda p:0 if all(0<=x<1 for x in p) else None)
        lines = VolumeMesh.streamlines(mesh,[(0,0,1)],.5,box_planes(mesh.low,mesh.high,(False,False,True)))
        self.assertTrue(any(path[0][2]==0 for path in lines))
        self.assertTrue(all(0 <= b[2]-a[2] < .03 for path in lines for a,b in zip(path,path[1:])))

    def test_independent_mapping(self):
        from foamstudio.result_style import glyph_style
        palette = [bytes([i]*3) for i in range(256)]
        style = Style(color_by="Campo exibido",length_by="Velocidade |U|",min_size=0,size=40)
        self.assertEqual(glyph_style(style,1,4,-3,-3,3,palette),(10,palette[0]))
        self.assertEqual(glyph_style(style,1,4,3,-3,3,palette),(10,palette[-1]))
    def test_native_periodic_pair(self):
        from foamstudio.stream_periodic import cyclic_planes,advance
        mesh = SimpleNamespace(points=[(x,y,z) for x in (0,1) for y in (0,1) for z in (0,1)],
                               faces=[(0,1,3,2),(4,6,7,5)])
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path/"boundary").write_text("2\n(\na { type cyclic; neighbourPatch b; nFaces 1; startFace 0; }\n"
                                          "b { type cyclic; neighbourPatch a; nFaces 1; startFace 1; }\n)")
            for planar in (True,False):
                planes = cyclic_planes(path,mesh,None,planar)
                self.assertEqual(len(planes),2)
                start = (.9,.5) if planar else (.9,.5,.5)
                point,cuts = advance(start,(1.1,*start[1:]),planes)
                self.assertEqual(len(cuts),1)
                self.assertAlmostEqual(point[0],.1)

    def test_fitted_interpolation(self):
        from foamstudio.streamlines import velocity_sampler,cell_locator
        from foamstudio.field_data import FittedMesh
        mesh = FittedMesh((0,0,0),(2,1,1),(((0,0),(1,0),(1,1),(0,1)),((1,0),(2,0),(2,1),(1,1))))
        sample = velocity_sampler(mesh,cell_locator(mesh),[(1,0,0),(3,0,0)])
        self.assertAlmostEqual(sample(.75,.5)[0],1.5)
        self.assertAlmostEqual(sample(1.25,.5)[0],2.5)
