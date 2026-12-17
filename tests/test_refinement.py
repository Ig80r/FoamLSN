"""Mesh-size regions must refine fluid without changing its boundaries."""
import json
import math
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from foamstudio.backend import OpenFoam
from foamstudio.geometry import BoundaryRoles,Solid
from foamstudio.gmsh_mesh import geometry_script
from foamstudio.project import Box,Project,Resolution,RefinementRegion,mesh_choice,mesh_methods
from foamstudio.refinement import additional_cells,outer_wall_segments,size_controls
from foamstudio.remesh_planar import imported_geometry_script
from foamstudio.snappy import snappy_contents
from foamstudio.ui import Studio


def region(**changes):
    return replace(RefinementRegion(Solid('rectangle','Fine fluid',.7,.1,.005,.15,.08,.01),.004,.02),**changes)


class RefinementTests(unittest.TestCase):
    def test_presets_and_saved_regions_round_trip_without_becoming_solids(self):
        for choice in ('gmsh','gmsh_quad','gmsh_bamg','external_tri','external_quad','external_bamg'):
            self.assertEqual(mesh_choice(Resolution(method=choice)),choice)
        self.assertEqual(len(mesh_methods(True)),8)
        self.assertEqual(len(mesh_methods(True,imported=True)),4)
        project=Project('Fine',Box(1,.2,.01),Resolution(method='gmsh_quad',refine_outer_walls=True,
                        outer_wall_size=.003),refinement_regions=(region(),))
        with TemporaryDirectory(dir='.') as folder:
            path=Path(folder)/'project.json';project.save(path)
            self.assertEqual(Project.load(path),project)
            self.assertEqual(json.loads(path.read_text())['solids'],[])
        self.assertFalse(project.same_mesh(replace(project,refinement_regions=())))
        self.assertFalse(project.same_mesh(replace(project,mesh=replace(project.mesh,outer_wall_size=.002))))

    def test_invalid_sizes_and_unsupported_modes_are_reported(self):
        for size in (0,-.1,math.nan,math.inf):
            with self.assertRaises(ValueError):region(cell_size=size)
        with self.assertRaisesRegex(ValueError,'2D'):
            Project('3D',Box(planar=False),refinement_regions=(region(),))
        with self.assertRaisesRegex(ValueError,'radiais'):
            Project('Radial',mesh=Resolution(method='ogrid'),refinement_regions=(region(),))
        asset={'dimension':2,'name':'square.msh','scale':1.,'data':''}
        with self.assertRaisesRegex(ValueError,'regerar'):
            Project('Preserved',mesh=Resolution(method='external'),external=asset,refinement_regions=(region(),))

    def test_gmsh_regions_add_only_size_fields_and_wall_control_is_independent(self):
        project=Project('Fine',Box(1,.2,.01),Resolution(method='gmsh',gmsh_size=.025,refine_obstacles=False),
                        solids=(Solid('circle','Obstacle',.3,.1,.005,.025),))
        plain=geometry_script(project)
        marked=geometry_script(replace(project,refinement_regions=(region(),)))
        geometry=lambda text:[line for line in text.splitlines() if line.startswith(('Point(','Line(','Circle(','Curve Loop(','Plane Surface(','Physical '))]
        self.assertEqual(geometry(plain),geometry(marked))
        self.assertIn('MathEval',marked)
        self.assertNotIn(' = Distance;',marked)
        wall=replace(project,mesh=replace(project.mesh,refine_outer_walls=True,outer_wall_size=.003))
        controls,tags,minimum=size_controls(wall,.025,outer_walls=(3,4),obstacles=(5,6))
        self.assertIn('CurvesList = {3, 4};','\n'.join(controls))
        self.assertNotIn('CurvesList = {5, 6};','\n'.join(controls))
        self.assertEqual(minimum,.003)
        self.assertTrue(tags)

    def test_cartesian_targets_exclude_ports_and_stop_at_requested_size(self):
        project=Project('Wall',Box(1,.2,.01),Resolution(refine_outer_walls=True,outer_wall_size=.01,outer_wall_band=.01))
        self.assertEqual(outer_wall_segments(project),(((0,0),(1,0)),((0,.2),(1,.2))))
        boxes=((0,.08,.02,.1),(.4,0,.42,.02),(.4,.08,.42,.1))
        self.assertEqual(additional_cells(project,boxes),{1})
        self.assertFalse(additional_cells(project,((.4,0,.405,.005),)))
        project=replace(project,mesh=replace(project.mesh,refine_outer_walls=False),refinement_regions=(region(),))
        boxes=((.69,.09,.71,.11),(.9,.09,.92,.11))
        self.assertEqual(additional_cells(project,boxes),{0})
        self.assertFalse(additional_cells(replace(project,refinement_regions=(region(enabled=False),)),boxes))

    def test_imported_hole_and_physical_names_survive_rebuilding(self):
        points=((0,0,0),(1,0,0),(1,1,0),(0,1,0),(.4,.4,0),(.6,.4,0),(.6,.6,0),(.4,.6,0))
        cells=tuple((3,list(vertices)) for vertices in ((0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)))
        boundary={(0,1):'floor',(1,2):'outlet',(2,3):'ceiling',(0,3):'inlet',
                  (4,5):'obstacle',(5,6):'obstacle',(6,7):'obstacle',(4,7):'obstacle'}
        asset={'dimension':2,'name':'ring.msh','scale':1.,'data':''}
        project=Project('Imported',Box(1,1,.01),Resolution(method='external_tri',gmsh_size=.1),external=asset)
        source=imported_geometry_script(project,points,cells,boundary)
        self.assertIn('Plane Surface(1) = {1, 2};',source)
        for name in ('floor','outlet','ceiling','inlet','obstacle'):
            self.assertIn(f'Physical Curve("{name}")',source)
        self.assertIn('Physical Surface("fluid") = {1};',source)

    def test_imported_periodic_contours_remain_paired(self):
        points=((0,0,0),(1,0,0),(1,1,0),(0,1,0))
        asset={'dimension':2,'name':'square.msh','scale':1.,'data':'','roles':{'left':'cyclic','right':'cyclic'}}
        project=Project('Periodic',Box(1,1,.01),Resolution(method='external_tri',gmsh_size=.1),external=asset,
                        patch_pairs=(('left','right',(1,0,0)),))
        script=imported_geometry_script(project,points,((3,[0,1,2,3]),),
                    {(0,1):'floor',(1,2):'right',(2,3):'ceiling',(0,3):'left'})
        self.assertIn('Periodic Curve {2} = {4} Translate {1, 0, 0};',script)

    def test_snappy_refinement_regions_do_not_become_wall_surfaces(self):
        project=Project('Snappy',Box(1,.2,.01),Resolution(method='snappy2d',refine_outer_walls=True),
                        solids=(Solid('circle','Obstacle',.3,.1,.005,.025),),refinement_regions=(region(),))
        source=snappy_contents(project)
        surfaces=source.split('refinementSurfaces')[1].split('resolveFeatureAngle')[0]
        self.assertNotIn('refine_region',surfaces)
        self.assertIn('refine_region_1 { mode inside;',source)
        self.assertIn('refine_outer_2',source)
        self.assertNotIn('refine_outer_0',source)


class RefinementWidgetTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.root.geometry('1080x780+5000+5000')
        def close():
            for job in self.root.tk.call('after','info'):self.root.after_cancel(job)
            self.root.destroy()
        self.addCleanup(close)
        self.temp=TemporaryDirectory(dir='.');self.addCleanup(self.temp.cleanup)
        folder=Path(self.temp.name).resolve()
        self.project=Project('Editor',Box(1,.2,.01),Resolution(method='gmsh'),refinement_regions=(region(),))
        path=folder/'project.json';self.project.save(path)
        self.app=Studio(self.root,OpenFoam(),folder/'ui');self.app._load(path)
        self.app._refresh_preview();self.app._show_regions(0)
        self.root.update();self.app.viewport.redraw();self.app.undo_history.clear()

    def test_mouse_handle_resizes_region_and_single_undo_restores_it(self):
        view=self.app.viewport
        self.assertEqual(view.shape_at(0),region().shape)
        point,vector=view.axis_handles[0]
        view._begin(SimpleNamespace(x=point[0],y=point[1],state=0))
        end=SimpleNamespace(x=point[0]+.02*vector[0],y=point[1]+.02*vector[1],state=0)
        view._orbit(end);self.root.update();view._release(end)
        self.assertAlmostEqual(self.app.refinement_regions[0].shape.a,.19)
        self.assertFalse(self.app.solids)
        self.assertEqual(len(self.app.undo_history.states),1)
        self.app.undo_geometry()
        self.assertEqual(self.app.refinement_regions,self.project.refinement_regions)

    def test_region_removal_and_method_selection_persist(self):
        self.app.remove_region();self.assertFalse(self.app.refinement_regions)
        self.app.undo_geometry();self.assertEqual(self.app.refinement_regions,self.project.refinement_regions)
        from foamstudio.project import MESH_METHODS
        self.app.form['method'][0].set(MESH_METHODS['gmsh_quad']);self.app._mesh_method_selected()
        self.assertEqual(mesh_choice(self.app._input().mesh),'gmsh_quad')
        self.app.gmsh_quads.set(False);self.app._gmsh_options_changed()
        self.assertEqual(self.app.form['method'][0].get(),MESH_METHODS['gmsh'])
        self.app.form['method'][0].set(MESH_METHODS['gmsh_quad']);self.app._mesh_method_selected()
        self.app.form['method'][0].set(MESH_METHODS['gmsh']);self.app._mesh_method_selected()
        self.assertEqual(mesh_choice(self.app._input().mesh),'gmsh')

    def test_transient_adaptation_controls_are_hidden_and_disabled(self):
        from foamstudio.project import MESH_METHODS
        self.app.form['method'][0].set(MESH_METHODS['uniform'])
        self.app.form['time_mode'][0].set('Transiente');self.app.adaptive.set(True)
        self.app.form['adapt_gradient'][0].set('123')
        self.app._set_project_controls()
        self.assertFalse(self.app.adaptation_controls.winfo_manager())
        self.assertFalse(self.app.field_rows['adapt_gradient'].winfo_manager())
        self.assertFalse(self.app.field_rows['adapt_threshold'].winfo_manager())
        self.assertFalse(self.app._input().flow.adaptive)
