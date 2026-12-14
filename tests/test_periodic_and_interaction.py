"""Periodic mesh topology, dimension handles, and accelerated preview contracts."""
import math
import os
import shutil
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from foamstudio.cad3d import build_volumes, volume_script, write_tetra_mesh
from foamstudio.geometry import Part, Solid
from foamstudio.gmsh_import import create_msh, load_project, mesh_parts, read_msh, write_2d, write_3d
from foamstudio.gmsh_mesh import geometry_script, run_gmsh
from foamstudio.manipulation import axis_direction, axis_extent, resize_axis
from foamstudio.mesh import dictionary_header
from foamstudio.mesh_inspection import obstacle_boundaries, outer_patches
from foamstudio.periodic import order_faces, translated_pair
from foamstudio.project import Box, Project, Resolution
from foamstudio.viewport import preview_surface
from foamstudio.volume_view import Surface, VolumeMesh, _draw, rasterize_surface

GMSH=os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")


class DimensionHandleTests(unittest.TestCase):
    def test_independent_sizes_keep_centre_angle_and_other_dimensions(self):
        shape=Solid("rectangle","Plate",1,2,.1,.8,.4,.2,angle=35)
        updated=resize_axis(shape,0,.1)
        self.assertAlmostEqual(updated.a,1.)
        self.assertEqual((updated.x,updated.y,updated.angle,updated.b,updated.c),(1,2,35,.4,.2))
        updated=resize_axis(shape,1,-.1)
        self.assertAlmostEqual(updated.b,.2)
        self.assertEqual(updated.a,shape.a)
        self.assertGreater(resize_axis(shape,1,-100).b,0)
        direction=axis_direction(shape,0)
        self.assertAlmostEqual(direction[0],math.cos(math.radians(35)))
        self.assertAlmostEqual(direction[1],math.sin(math.radians(35)))

    def test_circle_and_sphere_become_ellipse_and_ellipsoid(self):
        circle=Solid("circle","Disc",0,0,0,.2,.8,.1)
        ellipse=resize_axis(circle,1,.1)
        self.assertEqual(ellipse.kind,"ellipse")
        self.assertAlmostEqual(ellipse.a,.2)
        self.assertAlmostEqual(ellipse.b,.3)
        sphere=Solid("sphere","Ball",0,0,0,.2)
        ellipsoid=resize_axis(sphere,0,.1)
        self.assertEqual(ellipsoid.kind,"ellipsoid")
        self.assertAlmostEqual(ellipsoid.a,.3)
        self.assertEqual((ellipsoid.b,ellipsoid.c),(.2,.2))

    def test_polygon_and_volume_axis_handles(self):
        shape=Solid.polygon("Profile",((0,0),(.2,0),(.1,.3)),.1)
        updated=resize_axis(shape,0,.1)
        self.assertAlmostEqual(updated.a,.4)
        self.assertEqual(updated.vertices,shape.vertices)
        box=Solid("box","Box",1,1,1,.4,.6,.8)
        self.assertAlmostEqual(resize_axis(box,2,.1).c,1.)
        self.assertEqual(axis_extent(box,2),.4)

    def test_native_surface_raster_keeps_face_labels(self):
        if _draw is None:
            self.skipTest("No native compiler/renderer available")
        face=Surface(((0,0,1),(20,0,1),(0,20,1)),((0,1,2),),(0,))
        result=rasterize_surface(face,face.points,24,24,bytes((255,128,0)),bytes(3),shaded=False)
        self.assertIsNotNone(result)
        self.assertEqual(result[1][0],1)
        self.assertEqual(result[1][23*24+23],0)
        self.assertIn(bytes((255,128,0)),result[0])

    def test_preview_geometry_is_cached_and_excludes_wireframe_domain(self):
        box=Box(1,1,1,False)
        shapes=(Solid("box","Domain",.5,.5,.5,1,1,1),Solid("sphere","Ball",.5,.5,.5,.1))
        a=preview_surface(shapes,box,frozenset((0,)))
        b=preview_surface(shapes,box,frozenset((0,)))
        self.assertIs(a,b)
        self.assertEqual(set(a.labels),{1})


class PeriodicValidationTests(unittest.TestCase):
    def test_pair_configuration_is_validated_and_persisted(self):
        p=Project("CAD",Box(1,1,1,False),Resolution(method="gmsh3d"))
        pairs=(("cad_1","cad_2",(0,1,0)),)
        with self.assertRaisesRegex(ValueError,"parceiras"):
            replace(p,patch_pairs=pairs)
        p=replace(p,volume_roles=((1,"cyclic"),(2,"cyclic")),patch_pairs=pairs)
        root=Path("workspace");root.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=root) as folder:
            path=Path(folder)/"project.json";p.save(path)
            self.assertEqual(Project.load(path),p)
        self.assertFalse(p.same_mesh(replace(p,patch_pairs=(("cad_1","cad_2",(0,2,0)),))))
        with self.assertRaises(ValueError):
            replace(p,patch_pairs=(("cad_1","cad_1",(0,1,0)),))

    def test_equal_face_count_with_wrong_vertex_positions_is_rejected(self):
        points=[(0,0,0),(0,1,0),(0,0,1),(1,0,0),(1,.5,0),(1,0,1)]
        groups={"a":[(0,(0,2,1))],"b":[(1,(3,4,5))]}
        with self.assertRaisesRegex(ValueError,"não conforme"):
            order_faces(groups,points,(("a","b",(1,0,0)),))


@unittest.skipUnless(GMSH,"Set FOAMSTUDIO_GMSH for real mesh generation")
class PeriodicGmshTests(unittest.TestCase):
    def setUp(self):
        root=Path("workspace");root.mkdir(exist_ok=True)
        self.temp=TemporaryDirectory(dir=root);self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.cancel=threading.Event();self.log=[]

    def generate(self,project,name):
        case=self.root/name;case.mkdir()
        msh=run_gmsh(volume_script(project),3,case,self.log.append,self.cancel,GMSH)
        output=case/"constant/polyMesh"
        write_tetra_mesh(msh,project,output,dictionary_header)
        return case,VolumeMesh(output)

    def base(self):
        p=Project("Periodic CAD",Box(1,.5,.4,False),Resolution(method="gmsh3d",gmsh_size=.13))
        return build_volumes(p,(Part(Solid("box","Domain",.5,.25,.2,1,.5,.4)),
                                Part(Solid("sphere","Obstacle",.5,.25,.2,.075),"obstacle")))

    def side_pair(self,mesh,axis):
        result=[]
        for value in (mesh.low[axis],mesh.high[axis]):
            result.append(next(name for name,span in mesh.patches.items() if
                all(abs(mesh.points[p][axis]-value)<1e-8 for i in span for p in mesh.faces[i])))
        return tuple(result)

    def test_native_cad_periodicity_and_visible_internal_obstacle(self):
        project=self.base()
        _,mesh=self.generate(project,"initial")
        a,b=self.side_pair(mesh,1)
        shift=translated_pair(mesh,a,b)
        self.assertAlmostEqual(shift[1],.5)
        roles=tuple((int(n.removeprefix("cad_")),"cyclic") for n in (a,b))
        project=replace(project,volume_roles=roles,patch_pairs=((a,b,shift),))
        case,mesh=self.generate(project,"periodic")
        boundary=(case/"constant/polyMesh/boundary").read_text()
        self.assertIn("type cyclic",boundary)
        self.assertIn(f"neighbourPatch {b}",boundary)
        groups={name:[(mesh.owners[i],mesh.faces[i]) for i in mesh.patches[name]] for name in (a,b)}
        order_faces(groups,mesh.points,project.patch_pairs)
        obstacles=obstacle_boundaries(mesh,project)
        inside={p for _,names in obstacles for p in names}
        self.assertTrue(inside)
        self.assertTrue(inside.isdisjoint(outer_patches(mesh)))
        surface=mesh.surface(patch_colors=True,only=inside)
        self.assertTrue(surface.triangles)
        self.assertTrue(set(surface.labels).isdisjoint({list(mesh.patches).index(a),list(mesh.patches).index(b)}))
        with self.assertRaises(ValueError):
            translated_pair(mesh,a,next(iter(inside)))

    def test_imported_geo_preserves_entity_mapping_and_periodic_surface(self):
        source=self.root/"cube.geo"
        source.write_text(volume_script(self.base()),encoding="ascii")
        first=self.root/"load";first.mkdir()
        p=load_project(source,"Imported",3,1,first,self.log.append,self.cancel,GMSH)
        pts,cells,boundary=mesh_parts(read_msh(first/"geometry.msh",1),3)
        output=first/"constant/polyMesh";write_3d(p,output,dictionary_header,pts,cells,boundary)
        mesh=VolumeMesh(output);a,b=self.side_pair(mesh,2)
        shift=translated_pair(mesh,a,b)
        p=replace(p,external={**p.external,"roles":{a:"cyclic",b:"cyclic"}},patch_pairs=((a,b,shift),))
        second=self.root/"remesh";second.mkdir()
        msh=create_msh(p.external,second,self.log.append,self.cancel,GMSH,size=.14,pairs=p.patch_pairs)
        write_3d(p,second/"polyMesh",dictionary_header,*mesh_parts(read_msh(msh,1),3))
        self.assertIn("type cyclic",(second/"polyMesh/boundary").read_text())

    def test_imported_planar_geo_can_pair_periodic_curves(self):
        native=Project("Planar",Box(1,.4,.02),Resolution(method="gmsh",gmsh_size=.08))
        source=self.root/"plane.geo";source.write_text(geometry_script(native),encoding="ascii")
        first=self.root/"load";first.mkdir()
        p=load_project(source,"Plane",2,1,first,self.log.append,self.cancel,GMSH)
        points,cells,boundary=mesh_parts(read_msh(first/"geometry.msh",1),2)
        output=first/"polyMesh";write_2d(p,output,dictionary_header,points,cells,boundary)
        shift=translated_pair(VolumeMesh(output),"lower","upper")
        p=replace(p,external={**p.external,"roles":{"lower":"cyclic","upper":"cyclic"}},patch_pairs=(("lower","upper",shift),))
        second=self.root/"periodic";second.mkdir()
        msh=create_msh(p.external,second,self.log.append,self.cancel,GMSH,size=.08,pairs=p.patch_pairs)
        write_2d(p,second/"polyMesh",dictionary_header,*mesh_parts(read_msh(msh,1),2))
        self.assertIn("neighbourPatch upper",(second/"polyMesh/boundary").read_text())


if __name__=="__main__":
    unittest.main()
