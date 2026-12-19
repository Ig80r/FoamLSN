"""One editable obstacle, clipped periodic images, and conformal fluid seams."""
import math
import os
from pathlib import Path
import threading
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import tkinter as tk
import unittest
from dataclasses import replace

from foamstudio.geometry import BoundaryRoles, Part, Profile, Solid
from foamstudio.gmsh_mesh import geometry_script, generate_gmsh
from foamstudio.mesh import dictionary_header, synchronize_periodic_cut, topo_set_dict
from foamstudio.periodic import order_faces
from foamstudio.periodic_geometry import box_axes, fluid_loops, image_rows, planar_pieces
from foamstudio.planar import area
from foamstudio.project import Box, Project, Resolution
from foamstudio.viewport import Viewport, preview_triangles
from foamstudio.volume_view import VolumeMesh
from foamstudio.domain_edit import build_assembly


def periodic(shape=None,*,axes=(0,),method='gmsh'):
    roles=BoundaryRoles()
    for axis in axes:roles=roles.update(axis*2,'cyclic')
    return Project('Periodic obstacle',Box(1,1,.05),Resolution(24,24,method=method,gmsh_size=.12),
                   solids=(shape or Solid('circle','Disc',.96,.5,.025,.15),),boundaries=roles)


class PeriodicObstacleTests(unittest.TestCase):
    def test_periodic_circles_do_not_explode_into_short_chords(self):
        project = periodic()
        project = replace(project, solids=(*project.solids, Solid("circle","Interior",.45,.5,.025,.08)))
        script = geometry_script(project)
        self.assertIn('Physical Curve("solid_2")', script)
        self.assertIn('Periodic Curve',script)
        self.assertGreaterEqual(script.count("Circle("), 8)
        self.assertLess(script.count("Line("), 12)

    def test_corner_split_preserves_boundary_and_area(self):
        from foamstudio.gmsh_mesh import split_corner_triangles
        xy = [(0,0),(1,0),(0,1)]
        parts = split_corner_triangles(xy,[(0,1,2)],{(0,1):"a",(1,2):"b"},{"a":"wall","b":"slip"})
        self.assertEqual(len(parts),3)
        self.assertEqual([part[:2] for part in parts],[(0,1),(1,2),(2,0)])
        self.assertEqual(xy[-1],(1/3,1/3))

    def test_two_parts_preserve_area_and_single_saved_obstacle(self):
        project=periodic()
        rows=image_rows(project)
        self.assertEqual([i for i,_ in rows],[0,0])
        pieces=[p for _,image in rows for p in planar_pieces(project,image)]
        self.assertEqual(len(pieces),2)
        self.assertAlmostEqual(sum(abs(area(p)) for p in pieces),math.pi*.15**2,delta=math.pi*.15**2*.001)
        self.assertTrue(all(0<=x<=1 and 0<=y<=1 for p in pieces for x,y in p))
        with TemporaryDirectory() as folder:
            path=Path(folder)/'case.json';project.save(path);loaded=Project.load(path)
        self.assertEqual(loaded,project);self.assertEqual(len(loaded.solids),1)

    def test_corner_has_four_pieces_and_a_distant_centre_wraps(self):
        project=periodic(Solid('ellipse','Ellipse',-4.02,7.03,.025,.13,.08,angle=32),axes=(0,1))
        self.assertAlmostEqual(project.solids[0].x,.98);self.assertAlmostEqual(project.solids[0].y,.03)
        self.assertEqual(len(image_rows(project)),4)
        pieces=[p for _,image in image_rows(project) for p in planar_pieces(project,image)]
        self.assertEqual(len(pieces),4)
        self.assertAlmostEqual(sum(abs(area(p)) for p in pieces),math.pi*.13*.08,delta=math.pi*.13*.08*.001)

    def test_nonperiodic_edges_and_objects_larger_than_the_period_remain_invalid(self):
        with self.assertRaisesRegex(ValueError,'não periódicas'):
            periodic(Solid('circle','Disc',.95,.98,.025,.15))
        with self.assertRaisesRegex(ValueError,'menor que o período'):
            periodic(Solid('circle','Disc',.5,.5,.025,.6))
        with self.assertRaises(ValueError):replace(periodic(),boundaries=BoundaryRoles())
        with self.assertRaisesRegex(ValueError,'O-grid'):
            periodic(method='ogrid')

    def test_cut_edges_keep_their_original_patch_roles(self):
        shape=Solid('rectangle','Plate',.98,.5,.025,.25,.2,edge_roles=('wall','slip','inlet','outlet'),angle=23)
        project=periodic(shape)
        names={name for _,mapping in fluid_loops(project) for name in mapping}
        self.assertTrue({'inlet','outlet','solid_1_face_1','solid_1_face_2','solid_1_face_3','solid_1_face_4'}<=names)
        script=geometry_script(project)
        self.assertIn('Periodic Curve',script)
        self.assertNotIn('solid_2',script)

    def test_drawn_profile_uses_its_explicit_pair(self):
        profile=Profile(((0,0),(1,0),(1,1),(0,1)),('wall','cyclic','wall','cyclic'),((3,1),))
        project=replace(periodic(),profile=profile)
        self.assertEqual(len(image_rows(project)),2)
        self.assertIn('Physical Curve("face_2")',geometry_script(project))
        with self.assertRaisesRegex(ValueError,'não periódica'):
            replace(project,solids=(replace(project.solids[0],y=.98),))

    def test_assembly_keeps_the_periodic_pair_and_original_obstacle(self):
        project=periodic()
        parts=(Part(Solid('rectangle','Fluid',.5,.5,.025,1,1,.05)),Part(project.solids[0],'obstacle'))
        result=build_assembly(project,parts)
        self.assertEqual(result.solids,project.solids)
        self.assertTrue(result.profile.pairs)
        self.assertEqual(len(image_rows(result)),2)

    def test_cartesian_boundary_cell_removals_propagate_around_a_corner(self):
        from foamstudio.section_mesh import write_planar
        from foamstudio.field_data import read_items
        project=replace(periodic(axes=(0,1),method='uniform'),solids=())
        xy=[(i/4,j/2) for j in range(3) for i in range(5)]
        cells=[(j*5+i,j*5+i+1,(j+1)*5+i+1,(j+1)*5+i) for j in range(2) for i in range(4)]
        boundaries={}
        for j in range(2):boundaries[(j*5,(j+1)*5)]='inlet';boundaries[(j*5+4,(j+1)*5+4)]='outlet'
        for i in range(4):boundaries[(i,i+1)]='lower';boundaries[(10+i,11+i)]='upper'
        with TemporaryDirectory() as folder:
            root=Path(folder);mesh=root/'constant/polyMesh'
            write_planar(project,mesh,dictionary_header,xy,cells,boundaries,
                         {n:r for n,r,_ in project.boundary_specs()})
            target=mesh/'sets/fluidCells';target.parent.mkdir()
            target.write_text(dictionary_header('fluidCells','cellSet')+'7\n(\n0 1 2 3 4 5 6\n)\n')
            synchronize_periodic_cut(root,project)
            remaining=set(read_items(target,lambda body:list(map(int,body.split()))))
        self.assertEqual(remaining,{1,2,5,6})

    def test_3d_images_and_preview_are_clipped_in_z_too(self):
        roles=BoundaryRoles().update(4,'cyclic')
        project=Project('3D',Box(1,1,1,False),Resolution(12,12,12),
                        solids=(Solid('sphere','Sphere',.5,.5,.96,.15),),boundaries=roles)
        self.assertEqual(box_axes(project),(False,False,True))
        self.assertEqual(len(project.meshing_solids),2)
        self.assertIn('sphereToCell',topo_set_dict(project))
        for solid in project.meshing_solids:
            mesh=preview_triangles(solid,project.geometry,((0,0,0),(1,1,1)))
            self.assertTrue(mesh)
            self.assertTrue(all(0<=v<=1 for triangle in mesh for p in triangle for v in p))

    def test_fluid_loops_fast_path_matches_isolated_and_boundary_solids_and_caches(self):
        boundary=Solid('circle','Boundary',.96,.5,.025,.12)
        interior_circle=Solid('circle','InnerDisc',.4,.5,.025,.08)
        interior_rect=Solid('rectangle','InnerPlate',.65,.3,.025,.12,.06,angle=15,edge_roles=('wall','slip','inlet','outlet'))
        project=replace(periodic(boundary),solids=(boundary,interior_circle,interior_rect))
        loops=fluid_loops(project)
        self.assertIs(fluid_loops(project),loops)
        expected_area=1.0-math.pi*.12**2-math.pi*.08**2-.12*.06
        self.assertAlmostEqual(sum(area(loop) for loop,_ in loops),expected_area,delta=1e-3)
        self.assertEqual(sum(1 for loop,_ in loops if area(loop)>0),1)
        self.assertEqual(sum(1 for loop,_ in loops if area(loop)<0),2)
        names={name for _,mapping in loops for name in mapping}
        self.assertTrue({'solid_1','solid_2','solid_3_face_1','solid_3_face_2','solid_3_face_3','solid_3_face_4'}<=names)

    def test_cells_near_walls_spatial_filter_handles_many_obstacles(self):
        from foamstudio.local_refine import cells_near_walls
        solids=tuple(Solid('circle',f'D{i}',.1+.2*(i%4),.15+.25*(i//4),.025,.04) for i in range(12))
        project=Project('Many',Box(1,1,.05),Resolution(20,20,method='local',refine_band=.02),solids=solids)
        dx,dy=1/20,1/20
        cells=[(i*dx,j*dy,(i+1)*dx,(j+1)*dy) for j in range(20) for i in range(20)]
        selected=cells_near_walls(project,cells)
        self.assertTrue(selected)
        single_hits=set()
        for solid in solids:
            single=replace(project,solids=(solid,))
            single_hits.update(cells_near_walls(single,cells))
        self.assertEqual(selected,sorted(single_hits))


class PeriodicObstacleMouseTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.addCleanup(self.root.destroy);self.root.geometry('800x600+5000+5000')
        self.events=[]
        self.view=Viewport(self.root,show_grid=False,on_select=self.select,on_transform=self.move,on_release=lambda:self.events.append('released'))
        self.view.pack(fill='both',expand=True);self.root.update()
        self.view.project=periodic();self.view.manipulation_enabled=True;self.view.redraw()

    def select(self,index):self.view.selected_solid=index

    def move(self,index,candidate):
        self.assertEqual(index,0)
        self.view.project=replace(self.view.project,solids=(candidate,));self.view.schedule()

    def test_dragging_the_opposite_piece_moves_the_same_obstacle_across_the_seam(self):
        point=self.view.project_point((.03,.5,0))
        self.view._begin(SimpleNamespace(x=point[0],y=point[1],state=0))
        self.assertEqual(self.view.selected_solid,0)
        destination=SimpleNamespace(x=point[0]+.1*self.view.projection[0],y=point[1],state=0)
        self.view._orbit(destination);self.view.redraw();self.view._release(destination)
        self.assertAlmostEqual(self.view.project.solids[0].x,.06)
        self.assertEqual(len(self.view.project.solids),1);self.assertEqual(self.events,['released'])
        self.assertEqual(len(self.view.object_hits),2)

    def test_3d_view_renders_the_two_clipped_images_of_the_same_sphere(self):
        self.view.project=Project('3D',Box(1,1,1,False),Resolution(12,12,12),
                     solids=(Solid('sphere','Sphere',.5,.5,.96,.15),),boundaries=BoundaryRoles().update(4,'cyclic'))
        self.view.selected_solid=0;self.view.redraw()
        self.assertEqual([i for i,_,_ in self.view.object_hits],[0,0])
        self.assertTrue(all(len(path)>=3 for _,path,_ in self.view.object_hits))

    def test_main_editor_saves_the_wrapped_position_and_undo_restores_the_original(self):
        from foamstudio.backend import OpenFoam
        from foamstudio.ui import Studio
        self.view.destroy()
        with TemporaryDirectory() as folder:
            path=Path(folder)/'case.foamstudio.json';initial=periodic();initial.save(path)
            app=Studio(self.root,OpenFoam(),Path(folder)/'ui')
            app._load(path);app._refresh_preview();app._show_solids(0)
            app._transform_solid(0,replace(initial.solids[0],x=1.04));app._finish_solid_drag()
            self.assertAlmostEqual(app.solids[0].x,.04)
            self.assertAlmostEqual(app._input(mesh_only=True).solids[0].x,.04)
            app.undo_geometry()
            self.assertEqual(app.solids,initial.solids)
            app._solid_dialog(app.solids[0],0)
            dialog=next(w for w in self.root.winfo_children() if isinstance(w,tk.Toplevel))
            panel=dialog.winfo_children()[0]
            entries=[w for w in panel.winfo_children() if w.winfo_class()=='TEntry']
            entries[1].delete(0,'end');entries[1].insert(0,'1.08')
            next(w for w in panel.winfo_children() if w.winfo_class()=='TButton' and w.cget('text')=='Aplicar').invoke()
            self.assertAlmostEqual(app.solids[0].x,.08)
            self.assertFalse(dialog.winfo_exists())
            for job in self.root.tk.call('after','info'):self.root.after_cancel(job)


@unittest.skipUnless(os.environ.get('FOAMSTUDIO_GMSH'),'Requires configured Gmsh')
class PeriodicObstacleMeshTests(unittest.TestCase):
    def test_generated_meshes_have_matching_periodic_vertices(self):
        shapes=(Solid('circle','Disc',.96,.5,.025,.15),
                Solid('ellipse','Ellipse',.96,.97,.025,.13,.09,angle=31),
                Solid('rectangle','Plate',.02,.5,.025,.3,.2,angle=24),
                Solid.polygon('Concave',((.8,.3),(1.08,.3),(1.08,.7),(.94,.7),(.94,.5),(.8,.5)),.05))
        for shape in shapes:
            with self.subTest(kind=shape.kind),TemporaryDirectory() as folder:
                root=Path(folder);project=periodic(shape,axes=(0,1));output=root/'polyMesh'
                generate_gmsh(project,root,output,dictionary_header,lambda _:None,threading.Event(),os.environ['FOAMSTUDIO_GMSH'])
                mesh=VolumeMesh(output)
                groups={name:[(mesh.owners[i],mesh.faces[i]) for i in span] for name,span in mesh.patches.items()}
                pairs=[(a,b,(*shift,0)) for a,b,shift in project.periodic_translations()]
                order_faces(groups,mesh.points,pairs)
                self.assertTrue(any(name.startswith('solid_1') and span for name,span in mesh.patches.items()))
                self.assertTrue(all(-1e-10<=p[k]<=1+1e-10 for p in mesh.points for k in (0,1)))

    def test_coupled_preparation_accepts_the_matching_partial_fluid_openings(self):
        import json
        import test_cfdem
        from foamstudio.cfdem_project import prepare_coupled_project
        from foamstudio.project import DemSettings,Flow
        fixture=test_cfdem.CfdemSmokeTests('test_prepares_only_inputs_and_limits_the_run_to_five_exchanges')
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        for name in ('g','liggghtsCommands'):(fixture.tutorial/'CFD/constant'/name).write_text('test')
        for name in ('voidfraction','Us','Ksl','rho','vSmoothField','sSmoothField'):
            (fixture.tutorial/'CFD/0'/name).write_text('internalField uniform 1;\nboundaryField {}')
        project=periodic(Solid('circle','Disc',.5,.98,.025,.15),axes=(1,))
        project=replace(project,flow=Flow(regime='transient',iterations=3,delta_t=.001,cores=2),
                        dem=DemSettings(1000,3000,100,positions_m=((.2,.5),),coupling='two_way'))
        source=fixture.root/'wrapped-mesh';source.mkdir()
        generate_gmsh(project,source,source/'constant/polyMesh',dictionary_header,lambda _:None,threading.Event(),os.environ['FOAMSTUDIO_GMSH'])
        case=fixture.root/'coupled-wrapped'
        prepare_coupled_project(case,source,project,fixture.tutorial,threading.Event())
        config=json.loads((case/'cfdem-input.json').read_text())
        self.assertEqual(config['periodic_axes'],[False,True,False])
        self.assertIn('boundary f p f',(case/'DEM/in.liggghts_run').read_text())


if __name__=='__main__':unittest.main()
