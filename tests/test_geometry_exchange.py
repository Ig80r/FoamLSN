"""Geometry contracts and real Gmsh round trips for the desktop editor."""
import math
import os
import shutil
import struct
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from foamstudio.backend import Cancelled
from foamstudio.cad3d import build_volumes, volume_script, write_tetra_mesh
from foamstudio.domain_edit import build_assembly, part_profile
from foamstudio.exchange import (closed_stl, export_geometry, export_mesh_stl, normal,
                                 project_geo, read_stl, write_triangles)
from foamstudio.geometry import Part, Solid
from foamstudio.gmsh_import import load_project, mesh_parts, read_msh, write_3d
from foamstudio.gmsh_mesh import geometry_script, run_gmsh
from foamstudio.mesh import dictionary_header, prepare_case
from foamstudio.navigation import drag_translation
from foamstudio.planar import area
from foamstudio.project import Box, Project, Resolution
from foamstudio.surfaces import section, triangles

GMSH = os.environ.get("FOAMSTUDIO_GMSH") or shutil.which("gmsh")


class RotationTests(unittest.TestCase):
    def test_rotated_rectangle_bounds_and_persistence(self):
        box = Box(2, 2, .1)
        shape = Solid("rectangle", "Plate", 1, 1, .05, .8, .2, .1, angle=90)
        low, high = shape.bounds(box)
        for actual, expected in zip((*low, *high), (.9, .6, 0, 1.1, 1.4, .1)):
            self.assertAlmostEqual(actual, expected)
        self.assertAlmostEqual(area(section(shape)), .16)
        with TemporaryDirectory() as folder:
            project = Project("Rotation", box, Resolution(method="gmsh"), solids=(shape,), parts=(Part(shape, "obstacle"),))
            path = Path(folder)/"case.json"
            project.save(path)
            self.assertEqual(Project.load(path), project)
            # New fields remain optional for older project files.
            import json
            data = json.loads(path.read_text())
            data["solids"][0].pop("angle")
            data["parts"][0]["shape"].pop("angle")
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(Project.load(path).solids[0].angle, 0)
        with self.assertRaises(ValueError):
            replace(shape, angle=float("nan"))
        self.assertEqual(replace(shape, angle=-15).angle, 345)

    def test_rotated_polygon_preserves_edge_roles(self):
        shape = Solid.polygon("Triangle", ((.6,.7),(1.4,.7),(1.,1.3)), .1)
        shape = replace(shape, angle=37, edge_roles=("inlet","wall","slip"))
        project = Project("Polygon", Box(2,2,.1), Resolution(method="gmsh"), solids=(shape,))
        self.assertAlmostEqual(area(section(shape)), .24)
        self.assertEqual([s[1] for s in project.boundary_specs()[-3:]], ["inlet","wall","slip"])
        self.assertIn('Physical Curve("solid_1_face_3")', geometry_script(project))

    def test_ellipse_curve_controls_follow_rotation(self):
        shape = Solid("ellipse", "Ellipse", 1,1,.05,.4,.1,.1, angle=90)
        profile = part_profile(shape)
        self.assertAlmostEqual(profile.points[0][0], 1)
        self.assertAlmostEqual(profile.points[0][1], 1.4)
        for actual, expected in zip(shape.bounds(Box(2,2,.1))[0], (.9,.6,0)):
            self.assertAlmostEqual(actual, expected)
        self.assertGreater(profile.handles[0][1][1], 1)

    def test_rotated_shape_is_used_in_boolean_assembly_and_stl(self):
        box = Box(2,2,.1)
        domain = Part(Solid("rectangle","Domain",1,1,.05,2,2,.1))
        obstacle = Part(Solid("rectangle","Plate",1,1,.05,.8,.2,.1,angle=45), "obstacle")
        project = build_assembly(Project("Assembly",box), (domain,obstacle))
        self.assertEqual(project.solids[0].angle, 45)
        with TemporaryDirectory() as folder:
            case = Path(folder)
            legacy = replace(project, profile=None, mesh=Resolution(method="uniform"))
            prepare_case(case, legacy)
            self.assertTrue((case/"constant/triSurface/solid_1.stl").is_file())
            self.assertIn("searchableSurfaceToCell", (case/"system/topoSetDict").read_text())

    def test_screen_drag_moves_in_all_orthographic_views(self):
        for angle, elevation, plane in ((0,math.pi/2,"XY"),(0,0,"XZ"),(math.pi/2,0,"YZ"),(.6,.38,"view")):
            dx,dy,dz = drag_translation(20,30,100,angle,elevation,plane)
            screen_x = math.cos(angle)*dx + math.sin(angle)*dy
            screen_y = (-math.sin(angle)*dx+math.cos(angle)*dy)*math.sin(elevation)+dz*math.cos(elevation)
            self.assertAlmostEqual(screen_x,.2)
            self.assertAlmostEqual(screen_y,.3)


class STLTests(unittest.TestCase):
    def setUp(self):
        self.box = Box(1,1,1,False)
        self.shape = Solid("box","Cube",.5,.5,.5,1,1,1)
        self.faces = tuple(triangles(self.shape,self.box))

    def test_ascii_binary_and_winding_repair(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"cube.stl"
            write_triangles(path,self.faces)
            self.assertEqual(len(read_stl(path.read_bytes())),len(self.faces))
        data = b"solid binary header".ljust(80,b" ")+struct.pack("<I",len(self.faces))
        for face in self.faces:
            data += struct.pack("<12fH",0,0,0,*(v for p in face for v in p),0)
        parsed = read_stl(data)
        mixed = tuple(face[::-1] if i%2 else face for i,face in enumerate(parsed))
        fixed = closed_stl(mixed)
        for face in fixed:
            centre = tuple(sum(p[k] for p in face)/3-.5 for k in range(3))
            self.assertGreater(sum(a*b for a,b in zip(normal(face),centre)),0)

    def test_open_duplicate_degenerate_and_multiple_shells_are_rejected(self):
        with self.assertRaisesRegex(ValueError,"aberto"):
            closed_stl(self.faces[:-1])
        with self.assertRaisesRegex(ValueError,"duplicadas"):
            closed_stl((*self.faces,self.faces[0]))
        other = tuple(tuple((x+2,y,z) for x,y,z in face) for face in self.faces)
        with self.assertRaisesRegex(ValueError,"invólucro"):
            closed_stl((*self.faces,*other))
        with self.assertRaises(ValueError):
            read_stl(b"solid empty\nendsolid empty")

    def test_cancelled_export_preserves_existing_file(self):
        event=threading.Event(); event.set()
        with TemporaryDirectory() as folder:
            path=Path(folder)/"keep.stl"; path.write_text("keep")
            with self.assertRaises(Cancelled):
                export_geometry(Project("Cube",self.box),path,GMSH,lambda _:None,event)
            self.assertEqual(path.read_text(),"keep")


@unittest.skipUnless(GMSH, "Set FOAMSTUDIO_GMSH to enable real geometry round trips")
class GmshRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.cancel=threading.Event()
        self.messages=[]

    def export(self,project,name):
        path=self.root/name
        export_geometry(project,path,GMSH,self.messages.append,self.cancel)
        return path

    def test_rotated_planar_ellipse_and_polygon_mesh_with_holes(self):
        box=Box(2,2,.05)
        solids=(Solid("ellipse","Ellipse",.6,1,.025,.3,.1,.05,angle=38),
                Solid("rectangle","Plate",1.4,1,.025,.3,.15,.05,angle=62))
        project=Project("Planar",box,Resolution(method="gmsh",gmsh_size=.16,gmsh_wall_size=.08),solids=solids)
        msh=self.export(project,"planar.msh")
        points,cells,boundary=mesh_parts(read_msh(msh,1),2)
        self.assertTrue(cells)
        self.assertIn("solid_2",set(boundary.values()))
        stl=self.export(project,"planar.stl")
        faces=closed_stl(read_stl(stl.read_bytes()))
        self.assertGreater(len(faces),100)
        self.assertAlmostEqual(max(p[2] for face in faces for p in face),.05)

    def test_delaunay_ignores_external_subdivision_and_recombination_defaults(self):
        project = Project("Triangles", Box(1,.4,.02),
                          Resolution(method="gmsh",gmsh_algorithm="delaunay",gmsh_size=.09))
        defaults = "Mesh.SubdivisionAlgorithm = 1;\nMesh.RecombineAll = 1;\n"
        for quads in (False,True):
            current = replace(project,mesh=replace(project.mesh,gmsh_quads=quads))
            case = self.root / ("quads" if quads else "triangles")
            case.mkdir()
            msh = run_gmsh(defaults+geometry_script(current),2,case,self.messages.append,self.cancel,GMSH)
            _,cells,_ = mesh_parts(read_msh(msh,1),2)
            kinds = {kind for kind,_ in cells}
            if quads:
                self.assertIn(3,kinds)
            else:
                self.assertEqual(kinds,{2})

    def test_volume_boolean_export_and_mesh_surface_orientation(self):
        project=Project("Volume",Box(1,1,1,False),Resolution(method="gmsh3d",gmsh_size=.3))
        parts=(Part(Solid("box","Domain",.5,.5,.5,1,1,1)),
               Part(Solid("cylinder","Hole",.5,.5,.5,.15,.15,1.2),"obstacle"))
        project=build_volumes(project,parts)
        msh=self.export(project,"volume.msh")
        points,cells,boundary=mesh_parts(read_msh(msh,1),3)
        poly=self.root/"polyMesh"
        write_tetra_mesh(msh,project,poly,dictionary_header)
        exported=self.root/"mesh.stl"
        count=export_mesh_stl(poly,exported,self.cancel)
        faces = read_stl(exported.read_bytes())
        self.assertEqual(len(faces),count)
        self.assertEqual(faces,closed_stl(faces))
        self.assertGreater(count,20)
        self.assertIn("BooleanDifference",project_geo(project))

    def test_blender_style_binary_stl_import_scales_millimetres(self):
        shape=Solid("box","Cube",500,500,500,1000,1000,1000)
        faces=tuple(triangles(shape,Box(1000,1000,1000,False)))
        data=b"Blender STL".ljust(80,b" ")+struct.pack("<I",len(faces))
        for face in faces:
            data+=struct.pack("<12fH",0,0,0,*(v for p in face for v in p),0)
        source=self.root/"blender.stl"; source.write_bytes(data)
        scratch=self.root/"import"; scratch.mkdir()
        project=load_project(source,"Imported",3,.001,scratch,self.messages.append,self.cancel,GMSH)
        self.assertAlmostEqual(project.geometry.length,1)
        self.assertAlmostEqual(project.geometry.depth,1)
        self.assertTrue(project.external)
        points,cells,boundary=mesh_parts(read_msh(scratch/"geometry.msh",.001),3)
        self.assertTrue(cells)
        self.assertTrue(any(name.startswith("stl_") for name in boundary.values()))


if __name__ == "__main__":
    unittest.main()
