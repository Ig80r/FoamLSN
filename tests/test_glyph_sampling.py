import unittest
from dataclasses import replace
from types import SimpleNamespace
from foamstudio.field_data import Grid
from foamstudio.glyph_sampling import (ALL, NTH, BOUNDS, AREA, VOLUME, planar_samples,
                                        spatial_samples, glyph_values, vertex_colors)
from foamstudio.result_style import Style, default_vector_style
from foamstudio.streamlines import cell_locator
from foamstudio.volume_view import Surface


class GlyphSamplingTests(unittest.TestCase):
    def setUp(self):
        self.grid = Grid((3,1,1),(0,0,0),(5,1,1),(0,1,-1),2,((0,1,4,5),(0,1),(0,1)))
        self.velocity = [(1,0,0),(3,0,0),None]

    def sites(self, mode, **kwargs):
        return list(planar_samples(self.grid,cell_locator(self.grid),self.velocity,Style(sampling=mode,**kwargs)))

    def test_unique_vertices_and_stride(self):
        points = self.sites(ALL)
        self.assertEqual(len(points),6)
        self.assertEqual(self.sites(NTH,stride=2),points[::2])
        glyphs = list(glyph_values(points,self.velocity,[10,20,None]))
        self.assertIn(((1,0),(2.,0.,0.),2.,15.),glyphs)

    def test_area_weighting_and_seed(self):
        samples = self.sites(AREA,count=400)
        self.assertEqual(len(samples),400)
        self.assertEqual(samples,self.sites(AREA,count=400))
        self.assertNotEqual(samples,self.sites(AREA,count=400,seed=71))
        self.assertEqual(sum(x<1 for (x,y),_ in samples),100)
        self.assertTrue(all(0<=x<4 for (x,y),_ in samples+self.sites(BOUNDS)))

    def test_cut_and_volume(self):
        grid = SimpleNamespace(low=(0,0,0),high=(1,1,1),locate=lambda p:0 if p[2]<.4 else None)
        surface = Surface(((0,0,.5),(1,0,.5),(0,1,.5)),((0,1,2),),(0,))
        for mode in (BOUNDS,AREA,ALL,NTH):
            rows = list(spatial_samples(grid,surface,Style(sampling=mode)))
            self.assertTrue(rows)
            self.assertTrue(all(x+y<=1.000001 and z==.5 for (x,y,z),_ in rows))
        rows = list(spatial_samples(grid,surface,Style(sampling=VOLUME,count=123)))
        self.assertEqual(len(rows),123)
        self.assertTrue(all(p[2]<.4 for p,_ in rows))
        self.assertGreater(len(set(p[2] for p,_ in rows)),100)

    def test_shared_colors_keep_solid_background(self):
        colors = vertex_colors(self.grid,[10,20,None],lambda x:bytes([int(x)])*3,b"abc")
        self.assertEqual(len(colors),36)
        self.assertEqual(colors[3:6],bytes([15])*3)
        self.assertEqual(colors[-12:],b"abc"*4)
        self.assertEqual(default_vector_style(Style()).head,"Aberta")

class GlyphViews(unittest.TestCase):
    def test_volume_interior_and_return_to_cut(self):
        import tkinter as tk
        from foamstudio.analysis_views import FieldViewer
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.geometry("910x715+5000+5000")
        viewer = FieldViewer(root)
        viewer.pack(fill="both",expand=True)
        root.update()
        mesh = Surface(((0,0,.5),(1,0,.5),(0,1,.5)),((0,1,2),),(0,))
        viewer.volume_surface = mesh
        viewer.volume.bounds = ((0,0,0),(1,1,1))
        viewer.grid = SimpleNamespace(count=1,low=(0,0,0),high=(1,1,1),locate=lambda p:0,slice=lambda *a:mesh)
        viewer.fields = SimpleNamespace(read=lambda *a,**kw:[(1.,.3,.1)])
        viewer.values = [2.]
        viewer.glyphs.set(True)
        viewer._set_volume_mode(True)
        viewer.style_options = replace(default_vector_style(Style()),sampling=VOLUME,count=80)
        viewer.redraw()
        root.update()
        viewer.volume.redraw()
        self.assertTrue(viewer.volume.volume_cloud)
        self.assertEqual(len(viewer.volume.glyph_data),80)
        viewer.section_kind.set("Corte Z")
        viewer._volume_section_mode()
        viewer.volume.redraw()
        self.assertFalse(viewer.volume.volume_cloud)
        self.assertTrue(all(row[0][2]==.5 for row in viewer.volume.glyph_data))

    def test_vector_defaults_and_single_settings_button(self):
        import tkinter as tk
        from tkinter import ttk
        from foamstudio.analysis_views import FieldViewer
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.geometry("910x715+5000+5000")
        viewer = FieldViewer(root)
        viewer.pack(fill="both",expand=True)
        root.update()
        def buttons(parent):
            return {w.cget("text"):w for frame in parent.winfo_children()
                    for w in frame.winfo_children() if isinstance(w,ttk.Button)}
        self.assertNotIn("Vetores…",buttons(viewer))
        self.assertEqual(viewer.colormap.get(),"Clássico")
        defaults = viewer.style_options
        self.assertEqual((defaults.head, defaults.sampling, defaults.count),("Aberta",AREA,2500))
        viewer.colormap.set("Azul–âmbar")
        viewer.style_options = replace(defaults,count=23,head="Preenchida",background="#102030")
        for action in ("Cancelar","Aplicar"):
            buttons(viewer)["Aparência…"].invoke()
            dialog = root.grab_current()
            buttons(dialog)["Padrão"].invoke()
            buttons(dialog)[action].invoke()
            if action == "Cancelar":
                self.assertEqual(viewer.colormap.get(),"Azul–âmbar")
                self.assertEqual(viewer.style_options.count,23)
        self.assertEqual(viewer.colormap.get(),"Clássico")
        self.assertEqual(viewer.style_options,replace(defaults,background="#102030"))
        self.assertTrue(viewer.glyphs.get())

    def test_signed_velocity_and_pressure_independent_of_background(self):
        from foamstudio.analysis_views import FieldViewer
        from foamstudio.result_style import PRESSURE, COMPONENTS, glyph_style
        from unittest.mock import Mock
        style = Style(length_by=COMPONENTS[1],color_by=PRESSURE,min_size=2,size=42)
        view = SimpleNamespace(style_options=style,grid=SimpleNamespace(count=2),
                               time=SimpleNamespace(get=lambda:"500"),layer=SimpleNamespace(get=lambda:"1"),
                               quantity=SimpleNamespace(get=lambda:"Velocidade Ux"),
                               fields=SimpleNamespace(read=Mock(return_value=[7.,-3.])),
                               values=[1.,1.],_sample_sites=[((0,0),(0,)),((1,0),(1,))])
        vectors = [(1,-2,0),(1,3,0)]
        rows,mapping = FieldViewer._glyph_samples(view,vectors)
        palette = [bytes([i]*3) for i in range(256)]
        self.assertEqual(glyph_style(style,1,1,1,1,1,palette,mapping,0),(2,palette[255]))
        self.assertEqual(glyph_style(style,1,1,1,1,1,palette,mapping,1),(42,palette[0]))
        style = view.style_options = replace(style,color_by=COMPONENTS[2],length_by=PRESSURE)
        rows,mapping = FieldViewer._glyph_samples(view,vectors)
        self.assertEqual(glyph_style(style,1,1,1,1,1,palette,mapping,0),(42,palette[128]))
        view.fields.read.assert_called_once_with("500","p","scalar",2)
