"""Contract tests for project storage, case generation, and report parsing."""

import json
import os
import re
import shutil
import threading
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from foamstudio.adaptive import adaptive_directory, mapped_field
from foamstudio.backend import Cancelled, OpenFoam, decode_output, wsl_path
from foamstudio.cad3d import build_volumes, volume_script, write_tetra_mesh
from foamstudio.boundary_view import planar_boundaries
from foamstudio.domain_edit import apply_profile, build_assembly, combine_domain, domain_profile, with_boundaries
from foamstudio.exports import export_result, restore_bundle, save_bundle
from foamstudio.field_data import FittedMesh, Grid, PlanarMesh, field_data, field_times, read_topology
from foamstudio.geometry import BoundaryRoles, Part, Profile, Solid
from foamstudio.geometry_script import TEMPLATE, run_geometry_script
from foamstudio.gmsh_mesh import geometry_script, read_msh
from foamstudio.local_refine import cells_near_walls
from foamstudio.mesh import POLYMESH_FILES, block_mesh_dict, dictionary_header, latest_report, prepare_case, run_mesh, topo_set_dict
from foamstudio.navigation import Camera
from foamstudio.paths import PathDraft, split_curve
from foamstudio.planar import area, boolean
from foamstudio.project import RAS_MODELS, Box, Flow, Project, Resolution, mesh_methods
from foamstudio.quality import parse_check_mesh
from foamstudio.section_mesh import face_planes_ok, patches, perimeter, signed_area, split_cell, write_planar
from foamstudio.simulation import latest_simulation, prepare_simulation, run_simulation
from foamstudio.shape_presets import PALETTE, primitive
from foamstudio.solution_results import ResidualHistory, SolverHistory, internal_values, load_solver_history, read_residuals
from foamstudio.streamlines import cell_locator, trace, velocity_sampler, visible_runs
from foamstudio.supervise import main as run_supervisor, supervise
from foamstudio.surfaces import section, triangles
from foamstudio.volume_view import VolumeMesh


CASE_LOG = """Mesh stats
    points:        42
    faces:         63
    cells:         12
Overall number of cells of each type:
    hexahedra:     12
    tetrahedra:    0
    Max aspect ratio = 2.1 OK.
    Min volume = 3.3e-4. Max volume = 3.4e-4. Total volume = 0.004.
    Mesh non-orthogonality Max: 5 average: 3
    Max skewness = 0.2 OK.
    Cell determinant (wellposedness) : minimum: 0.95 average: 0.99
    Face interpolation weight : minimum: 0.5 average: 0.5
    Face volume ratio : minimum: 0.97 average: 0.99
Mesh OK.
End
"""


class StubOpenFoam:
    """A test double for the external process boundary."""

    distro = "test"
    bashrc = "/test/bashrc"
    version = "2606"

    def __init__(self, fail=False):
        self.fail = fail
        self.commands = []

    def run(self, args, case, log, cancel):
        self.commands.append(args)
        if cancel.is_set():
            raise Cancelled("Execução cancelada.")
        if self.fail:
            log("Falha do processo de teste.\n")
            return 1
        if args[0] == "blockMesh":
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            for name in POLYMESH_FILES:
                (mesh / name).touch()
        else:
            for name in ("fvSchemes", "fvSolution"):
                content = (case / "system" / name).read_text(encoding="ascii")
                if f"object      {name};" not in content:
                    raise AssertionError(f"Invalid header for system/{name}")
            log(CASE_LOG)
        return 0


class StubSolver(StubOpenFoam):
    def run(self, args, case, log, cancel):
        if args != ["simpleFoam"]:
            return super().run(args, case, log, cancel)
        self.commands.append(args)
        final = case / "45"
        final.mkdir()
        (final / "p").write_text("internalField uniform 0.002;\n", encoding="ascii")
        (final / "U").write_text("internalField uniform (0.12 0.05 0);\n", encoding="ascii")
        (final / "phi").write_text(
            "boundaryField\n{\n inlet { type calculated; value uniform -0.02; }\n"
            "outlet { type calculated; value uniform 0.02; }\n}\n", encoding="ascii",
        )
        log("Time = 45\nsmoothSolver: Solving for Ux, Initial residual = 1e-7, Final residual = 1e-9\n"
            "PCG: Solving for p, Initial residual = 3e-7, Final residual = 1e-9\n"
            "time step continuity errors : sum local = 1e-10, global = -1e-11, cumulative = 2e-9\n"
            "SIMPLE solution converged in 45 iterations\n")
        return 0


class ProjectAndMeshTests(unittest.TestCase):
    def setUp(self):
        workspace = Path("workspace")
        workspace.mkdir(exist_ok=True)
        temp = TemporaryDirectory(dir=workspace)
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "Projeto ç.foamstudio.json"
        self.project = Project("Canal com seção 2D", Box(1.0, 0.2, 0.02), Resolution(4, 3, 1))

    def test_shape_assembly_joins_via_later_bridge_and_keeps_editable_sources(self):
        def rectangle(name, x, y, a, b, role="fluid"):
            return Part(Solid("rectangle", name, x, y, .01, a, b, .02), role)

        inlet = rectangle("Entrada", .2, .1, .4, .2)
        outlet = rectangle("Saída", 1., .1, .4, .2)
        bridge = rectangle("Ponte", .6, .1, .5, .15)
        cylinder = Part(Solid("circle", "Cilindro", .2, .1, .01, .035, .035, .02), "obstacle")
        notch = rectangle("Recorte", .8, .18, .08, .08, "obstacle")
        guide = rectangle("Guia", 3., 3., 2., 2., "guide")
        with self.assertRaisesRegex(ValueError, "única região"):
            build_assembly(self.project, (inlet, outlet))
        parts = (inlet, outlet, bridge, cylinder, notch, guide)
        result = build_assembly(self.project, parts)
        self.assertEqual(result.mesh.method, "gmsh")
        self.assertEqual(result.solids, (cylinder.shape,))
        self.assertAlmostEqual(result.geometry.length, 1.2)
        self.assertIn("inlet", result.profile.roles)
        result.save(self.path)
        reopened = Project.load(self.path)
        self.assertEqual(reopened.parts, parts)
        self.assertEqual(build_assembly(reopened, reopened.parts), reopened)

    def test_primitive_palette_and_selectable_obstacle_faces(self):
        for kind, (_, label) in PALETTE.items():
            with self.subTest(kind=kind):
                shape = primitive(kind, label, .5, .1, self.project.geometry)
                self.assertGreater(area(section(shape)), 0)
        obstacle = Solid("rectangle", "Obstáculo", .5, .1, .01, .1, .05, .02,
                         edge_roles=("wall", "slip", "wall", "inlet"))
        project = replace(self.project, mesh=replace(self.project.mesh, method="gmsh"), solids=(obstacle,))
        sides = [row for row in planar_boundaries(project) if row[0][0] == "solid"]
        self.assertEqual([key for key, _, _, _ in sides], [("solid", 0, i) for i in range(4)])
        self.assertEqual([role for _, _, role, _ in sides], list(obstacle.edge_roles))
        self.assertIn('Physical Curve("solid_1_face_4")', geometry_script(project))
        self.assertEqual(project.boundary_specs()[-1], ("solid_1_face_4", "inlet", (-1., 0., 0)))

    def test_mesh_methods_match_dimension(self):
        self.assertEqual(set(mesh_methods(True)), {"gmsh", "gmsh_quad", "gmsh_bamg", "snappy2d", "uniform", "graded", "local", "ogrid"})
        self.assertEqual(set(mesh_methods(True, legacy="ogrid")), {*mesh_methods(True), "ogrid"})
        self.assertEqual(set(mesh_methods(False)), {"uniform", "graded", "snappy", "gmsh3d"})
        for planar, method in ((True, "snappy"), (False, "gmsh"), (False, "ogrid")):
            project = replace(self.project, geometry=replace(self.project.geometry, planar=planar),
                              mesh=replace(self.project.mesh, method=method))
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, "só aceita"):
                prepare_case(self.path.parent / "wrong_dimension", project)

    def test_volume_cad_conversion_preserves_cell_and_boundary_geometry(self):
        project = replace(self.project, geometry=Box(1, .5, .4, False))
        first = Part(Solid("box", "Volume", .5, .25, .2, 1, .5, .4))
        second = Part(Solid("box", "Extensão", 1., .25, .2, .3, .2, .2))
        hole = Part(Solid("sphere", "Obstáculo", .5, .25, .2, .1, .1, .1), "obstacle")
        project = build_volumes(project, (first, second, hole))
        self.assertIn("BooleanUnion", volume_script(project))
        self.assertIn("BooleanDifference", volume_script(project))
        project.save(self.path)
        self.assertEqual(Project.load(self.path), project)
        fixture = self.path.with_suffix(".msh")
        fixture.write_text("""$PhysicalNames
1
2 1 "cad_1"
$EndPhysicalNames
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
5
1 2 2 1 1 1 2 3
2 2 2 1 1 1 2 4
3 2 2 1 1 1 3 4
4 2 2 1 1 2 3 4
5 4 2 1 1 1 2 3 4
$EndElements
""", encoding="ascii")
        from foamstudio.mesh import dictionary_header

        mesh = self.path.parent / "polyMesh"
        self.assertEqual(write_tetra_mesh(fixture, project, mesh, dictionary_header), [("cad_1", "wall", None)])
        grid = VolumeMesh(mesh)
        self.assertEqual(grid.count, 4)
        self.assertEqual(len(grid.surface().triangles), 4)
        cut = grid.slice(2, .4)
        self.assertTrue(cut.triangles and cut.outlines)
        self.assertIsNotNone(grid.locate((.1, .1, .1)))
        self.assertIsNone(grid.locate((.6, .6, .6)))

    def test_project_bundle_restores_mesh_and_results(self):
        backend, cancel = StubSolver(), threading.Event()
        mesh = run_mesh(self.path, self.project, backend, lambda _: None, cancel)
        solution, expected = run_simulation(self.path, self.project, backend, lambda _: None, cancel)
        archive = self.path.parent / "restaurado.zip"
        save_bundle(archive, self.project, mesh, solution, cancel)
        restored = restore_bundle(archive, archive.parent, cancel)
        self.assertEqual(Project.load(restored), self.project)
        restored_mesh, _ = latest_report(restored, self.project, backend.version)
        restored_run, result = latest_simulation(restored_mesh, self.project)
        self.assertEqual(result, expected)
        self.assertEqual((restored_run / "45/p").read_bytes(), (solution / "45/p").read_bytes())
        self.assertTrue((restored_run / "case.foam").is_file())
        with self.assertRaises(FileExistsError):
            restore_bundle(archive, archive.parent, cancel)
        incomplete = self.path.parent / "invalid.zip"
        with ZipFile(incomplete, "w") as bundle:
            bundle.writestr("unexpected.json", "{}")
        with self.assertRaises(ValueError):
            restore_bundle(incomplete, incomplete.parent, cancel)
        self.assertFalse(incomplete.with_suffix("").exists())

    def test_geometry_script_changes_the_geometry_without_writing_the_project(self):
        self.project.save(self.path)
        script = self.path.parent / "manual.py"
        script.write_text(TEMPLATE, encoding="utf-8")
        revised = run_geometry_script(script, self.project, lambda _: None, threading.Event(), workspace=self.path.parent)
        self.assertEqual(revised.mesh.method, "gmsh")
        self.assertEqual((revised.solids[0].kind, revised.solids[0].a), ("circle", .035))
        self.assertEqual(Project.load(self.path), self.project)

    def test_streamlines_stop_at_a_solid_and_clip_to_the_plot(self):
        grid = Grid((3, 1, 1), (0, 0, 0), (3, 1, 1), (0, -1, 1), 2,
                    ((0, 1, 2, 3), (0, 1), (0, 1)))
        velocity = grid.slice([(1, 0, 0), (1, 0, 0)], 0)
        paths = trace((0, 0, 3, 1), cell_locator(grid), velocity)
        self.assertTrue(paths)
        self.assertTrue(all(all(x < 1 for x, _ in line) or all(x >= 2 for x, _ in line) for line in paths))
        self.assertEqual(list(visible_runs([(-1, .5), (.5, .5), (2, .5)], (0, 0, 1, 1))),
                         [[(0, .5), (.5, .5), (1, .5)]])

    def test_streamline_seed_direction_length_and_interpolation(self):
        grid = Grid((2, 1, 1), (0, 0, 0), (2, 1, 1), (0, 1), 2,
                    ((0, 1, 2), (0, 1), (0, 1)))
        vectors = ((1., 0., 0.), (3., 0., 0.))
        locate = cell_locator(grid)
        sample = velocity_sampler(grid, locate, vectors)
        self.assertEqual(sample(1., .5), (2., 0.))
        (forward,) = trace((0, 0, 2, 1), locate, vectors, seeds=((1., .5),),
                           direction="forward", max_length=.3, sample=sample)
        (backward,) = trace((0, 0, 2, 1), locate, vectors, seeds=((1., .5),),
                            direction="backward", max_length=.3, sample=sample)
        self.assertAlmostEqual(forward[-1][0], 1.3)
        self.assertAlmostEqual(backward[0][0], .7)
        self.assertEqual(backward[-1], (1., .5))

    def test_bezier_split_keeps_the_shape_and_boundary_role(self):
        original = domain_profile(self.project)
        draft = PathDraft(list(original.points), [None] * 4, list(range(4)), True)
        draft.curve(1)
        a, b = draft.points[1:3]
        controls = draft.handles[1]
        draft.remember()
        index = draft.insert(1, .5)
        middle = draft.points[index]
        quarter = split_curve(a, b, controls, .25)[0]
        split_quarter = split_curve(a, middle, draft.handles[1], .5)[0]
        for x, y in zip(quarter, split_quarter):
            self.assertAlmostEqual(x, y)
        profile = with_boundaries(draft.points, draft.handles, original, draft.sources)
        updated = apply_profile(self.project, profile, ())
        self.assertEqual(updated.profile.roles[1:3], ("outlet", "outlet"))
        self.assertIn("Bezier(2)", geometry_script(updated))
        self.assertIn("Bezier(3)", geometry_script(updated))
        updated.save(self.path)
        self.assertEqual(Project.load(self.path), updated)
        draft.undo()
        self.assertEqual(draft.handles[1], controls)
        self.assertEqual(len(draft.points), 4)

    def test_domain_operators_preserve_an_intact_bezier_and_boundary_roles(self):
        original = domain_profile(self.project)
        draft = PathDraft(list(original.points), [None] * 4, list(range(4)), True)
        draft.curve(2)
        curved = apply_profile(self.project, with_boundaries(draft.points, draft.handles, original, draft.sources), ())
        extension = Profile(((-.2, .05), (.15, .05), (.15, .13), (-.2, .13)))
        united = combine_domain(curved, extension, "union")
        self.assertAlmostEqual(united.geometry.length, 1.2)
        self.assertEqual(sum(pair is not None for pair in united.profile.handles), 1)
        self.assertIn("outlet", united.profile.roles)
        self.assertIn("inlet", united.profile.roles)
        cut = Profile(((.4, -.05), (.6, -.05), (.6, .06), (.4, .06)))
        notched = combine_domain(curved, cut, "difference")
        self.assertFalse(notched.solids)
        self.assertIn((.6, .06), notched.profile.points)
        inside = Profile(((.4, .05), (.6, .05), (.6, .12), (.4, .12)))
        holed = combine_domain(curved, inside, "difference")
        self.assertEqual(len(holed.solids), 1)
        self.assertAlmostEqual(area(section(holed.solids[0])), .014)
        overlap = combine_domain(curved, inside, "intersection")
        self.assertAlmostEqual(area(overlap.profile.points), .014)
        with self.assertRaisesRegex(ValueError, "única região"):
            combine_domain(curved, Profile(((2, 0), (3, 0), (3, 1), (2, 1))), "union")

    def test_moving_an_obstacle_across_the_domain_boundary_creates_a_wall_notch(self):
        obstacle = Solid("circle", "Cilindro", .5, .1, .01, .035, .035, .02)
        project = replace(self.project, solids=(obstacle,))
        points = section(obstacle, 96)
        cut = Profile(tuple((x, y - .09) for x, y in points))
        revised = combine_domain(project, cut, "difference", solid_index=0)
        self.assertFalse(revised.solids)
        self.assertLess(area(revised.profile.points), .2)
        self.assertEqual(set(revised.profile.roles), {"inlet", "outlet", "wall"})
        self.assertFalse(combine_domain(project, Profile(points), "union", solid_index=0).solids)

    def test_all_result_exports_keep_the_source_case_intact(self):
        class ExportBackend(StubSolver):
            def run(self, args, case, log, cancel):
                if args[0] not in ("foamToVTK", "foamToEnsight", "postProcess"):
                    return super().run(args, case, log, cancel)
                if args[0] == "postProcess":
                    for time in field_times(case):
                        (case / time / "C").write_text("internalField uniform (0.2 0.1 0.01);")
                else:
                    folder, name = ("EnSight", "case.case") if args[0] == "foamToEnsight" else (
                        "VTK", "case.vtk" if "-legacy" in args else "case.vtm")
                    (case / folder).mkdir()
                    (case / folder / name).touch()
                return 0

        backend, cancel = ExportBackend(), threading.Event()
        run_mesh(self.path, self.project, backend, lambda _: None, cancel)
        source, _ = run_simulation(self.path, self.project, backend, lambda _: None, cancel)
        (source / "constant/polyMesh/owner").write_text("1\n(0)\n")
        (source / "constant/polyMesh/neighbour").write_text("0\n()\n")
        target = self.path.parent / "exports"
        export_result(source, target, "all", backend, lambda _: None, cancel)
        expected = ("openfoam/case.foam", "openfoam/45/U", "vtk/case.vtm", "legacy/case.vtk",
                    "ensight/case.case", "csv/fields.csv", "csv/residuals.csv", "json/result.json")
        self.assertTrue(all((target / file).is_file() for file in expected))
        self.assertIn("45,0,0.2,0.1,0.01,0.12,0.05,0.0,0.13", (target / "csv/fields.csv").read_text())
        self.assertFalse((source / "45/C").exists())
        failed = self.path.parent / "failed"
        with self.assertRaisesRegex(RuntimeError, "foamToVTK"):
            export_result(source, failed, "vtk", StubOpenFoam(fail=True), lambda _: None, cancel)
        self.assertFalse(failed.exists())

    def test_save_open_and_reject_invalid_values(self):
        self.project.save(self.path)
        self.assertEqual(Project.load(self.path), self.project)
        with self.assertRaises(ValueError):
            Box(length=float("nan"))
        with self.assertRaises(ValueError):
            Resolution(nx=0)
        self.path.write_text(json.dumps({"schema": 2}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "incompatível"):
            Project.load(self.path)

    def test_custom_polygon_faces_and_urans_case(self):
        left = ((.3, .1), (.55, .1), (.55, .34), (.3, .34))
        right = ((.45, .2), (.65, .2), (.65, .38), (.45, .38))
        self.assertAlmostEqual(sum(map(area, boolean(left, right, "union"))), .082)
        clipped, = boolean(left, right, "difference")
        self.assertAlmostEqual(area(clipped), .046)
        obstacle = Solid.polygon("Recorte", clipped, .02)
        profile = Profile(((0, 0), (.8, 0), (1, .6), (.2, .6)), ("cyclic", "outlet", "cyclic", "inlet"), ((0, 2),))
        model = Project("Perfil", Box(1, .6, .02), Resolution(method="gmsh"),
                        Flow(regime="ke_transient", outer_correctors=3, pressure_correctors=4),
                        (obstacle,), profile=profile)
        model.save(self.path)
        self.assertEqual(Project.load(self.path), model)
        script = geometry_script(model)
        self.assertIn("Periodic Curve {3} = {1} Translate", script)
        self.assertIn('Physical Curve("solid_1_face_1")', script)
        source = self.path.parent / "mesh"
        poly = source / "constant/polyMesh"
        poly.mkdir(parents=True)
        for name in POLYMESH_FILES:
            (poly / name).touch()
        case = self.path.parent / "solver"
        prepare_simulation(case, source, model)
        self.assertIn("application     pimpleFoam;", (case / "system/controlDict").read_text())
        self.assertIn("nOuterCorrectors 3;", (case / "system/fvSolution").read_text())
        self.assertIn("div(phi,epsilon)", (case / "system/fvSchemes").read_text())
        self.assertIn("RASModel kEpsilon;", (case / "constant/turbulenceProperties").read_text())
        self.assertIn("solid_1_face_1 { type epsilonWallFunction;", (case / "0/epsilon").read_text())
        self.assertIn("face_4 { type fixedValue; value uniform", (case / "0/U").read_text())

    def test_gmsh_refines_short_polygon_edges_without_merging_boundary_groups(self):
        project = Project.load(Path("examples/canal2d-gmsh-periodico.foamstudio.json"))
        obstacle = Solid.polygon("Recorte", ((.3, .05), (.30005, .05001), (.4, .05), (.4, .15), (.3, .15)), .02)
        project = replace(project, solids=(obstacle,), mesh=replace(project.mesh, gmsh_size=.024, gmsh_wall_size=.008))
        script = geometry_script(project)
        self.assertIn('Physical Curve("solid_1_face_1") = {5};', script)
        self.assertIn("Field[3].CurvesList = {5};", script)
        self.assertIn("Field[5].FieldsList = {2, 4};", script)
        self.assertIn("Background Field = 5;", script)
        minimum = float(re.search(r"Mesh\.MeshSizeMin = ([^;]+);", script)[1])
        self.assertGreater(minimum, .000025)
        self.assertLess(minimum, .000051)
        self.assertIn("Periodic Curve {3} = {1} Translate", script)

    def test_gmsh_planar_case_converts_named_periodic_edges_and_runs_check_mesh(self):
        project = Project.load(Path("examples/canal2d-gmsh-periodico.foamstudio.json"))
        geo = geometry_script(project)
        self.assertIn("Mesh.Algorithm = 5;", geo)
        self.assertIn("Periodic Curve {3} = {1} Translate", geo)
        self.assertIn('Physical Curve("solid_1")', geo)
        self.assertIn("Field[2] = Threshold;", geo)
        self.assertIn("Recombine Surface {1};", geometry_script(replace(project, mesh=replace(project.mesh, gmsh_quads=True))))
        coordinates = [(0, 0), (1, 0), (1, .2), (0, .2), (.37, .06), (.47, .06), (.47, .14), (.37, .14)]
        groups = ['1 1 "lower"', '1 2 "outlet"', '1 3 "upper"', '1 4 "inlet"', '1 5 "solid_1"', '2 6 "fluid"']
        elements = []
        for i in range(4):
            a, b = i + 1, (i + 1) % 4 + 1
            elements.extend([(1, 2, a, a, a, b), (1, 2, 5, 5, a + 4, b + 4),
                             (2, 2, 6, 1, a, b, b + 4), (2, 2, 6, 1, a, b + 4, a + 4)])
        lines = ["$MeshFormat", "2.2 0 8", "$EndMeshFormat", "$PhysicalNames", str(len(groups)), *groups,
                 "$EndPhysicalNames", "$Nodes", str(len(coordinates)),
                 *(f"{i} {x} {y} 0" for i, (x, y) in enumerate(coordinates, 1)), "$EndNodes",
                 "$Elements", str(len(elements)), *(" ".join(map(str, (i, *row)))
                                                    for i, row in enumerate(elements, 1)), "$EndElements"]

        def generate(project, case, output, header, emit, cancel, executable):
            self.assertEqual(executable, "gmsh-test")
            msh = case / "geometry.msh"
            msh.write_text("\n".join(lines), encoding="ascii")
            write_planar(project, output, header, *read_msh(msh, project))

        backend = StubOpenFoam()
        with patch("foamstudio.mesh.generate_gmsh", side_effect=generate):
            case = run_mesh(self.path, project, backend, lambda _: None, threading.Event(), gmsh_executable="gmsh-test")
        self.assertEqual([command[0] for command in backend.commands], ["checkMesh"])
        mesh = case / "constant/polyMesh"
        self.assertEqual(FittedMesh.load(mesh).count, 8)
        boundary = (mesh / "boundary").read_text()
        self.assertIn("upper { type cyclic; neighbourPatch lower;", boundary)
        self.assertIn("solid_1 { type wall;", boundary)
        self.assertEqual(len(patches(mesh / "boundary")["frontAndBack"]), 16)
        points, faces, _, _ = read_topology(mesh)
        patch_faces = patches(mesh / "boundary")
        for a, b in zip(patch_faces["lower"], patch_faces["upper"]):
            lower = faces[a]
            upper = faces[b][:1] + faces[b][:0:-1]
            self.assertEqual([(points[i][0], points[i][2]) for i in lower],
                             [(points[i][0], points[i][2]) for i in upper])
        simulation = self.path.parent / "gmsh-solver"
        prepare_simulation(simulation, case, project)
        velocity = (simulation / "0/U").read_text()
        self.assertIn("solid_1 { type noSlip; }", velocity)
        self.assertIn("lower { type cyclic; }", velocity)

    def test_planar_has_one_cell_and_opposite_empty_faces(self):
        project = Project("2D", Box(), Resolution(15, 10, 9))
        dictionary = block_mesh_dict(project)
        self.assertIn("(15 10 1) simpleGrading", dictionary)
        self.assertIn("type empty; faces ((0 3 2 1) (4 5 6 7));", dictionary)

    def test_3d_respects_depth_and_wall_patches(self):
        dictionary = block_mesh_dict(Project("3D", Box(planar=False), Resolution(5, 4, 3)))
        self.assertIn("(5 4 3) simpleGrading", dictionary)
        self.assertIn("back { type wall;", dictionary)
        self.assertNotIn("type empty", dictionary)

    def test_ogrid_builds_curved_native_blocks_and_preserves_boundary_types(self):
        project = Project.load(Path("examples/canal2d-ogrid.foamstudio.json"))
        project = replace(project, boundaries=project.boundaries.update(2, "cyclic"))
        backend = StubOpenFoam()
        case = run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        dictionary = (case / "system/blockMeshDict").read_text()
        self.assertEqual([command[0] for command in backend.commands], ["blockMesh", "checkMesh"])
        self.assertEqual(dictionary.count("hex ("), 4)
        self.assertEqual(dictionary.count("arc "), 8)
        self.assertIn("(48 18 1) simpleGrading (1 0.25 1)", dictionary)
        self.assertIn("lower { type cyclic; neighbourPatch upper;", dictionary)
        self.assertIn("obstacles { type wall;", dictionary)
        self.assertIn("frontAndBack { type empty;", dictionary)
        self.assertFalse((case / "system/topoSetDict").exists())
        ellipse = replace(project, solids=(replace(project.solids[0], kind="ellipse", b=0.03),))
        self.assertEqual(block_mesh_dict(ellipse).count("spline "), 8)
        with self.assertRaisesRegex(ValueError, "círculo ou uma elipse"):
            block_mesh_dict(replace(project, solids=()))

    def test_local_refinement_marks_two_obstacles_before_subsetting(self):
        project = Project.load(Path("examples/canal2d-refino-local.foamstudio.json"))
        rectangles = (
            (0.02, 0.04, 0.04, 0.06),
            (0.30, 0.14, 0.31, 0.16),
            (0.61, 0.18, 0.63, 0.22),
            (0.25, 0.14, 0.26, 0.15),
        )
        self.assertEqual(cells_near_walls(project, rectangles), [1, 2])

        class LocalBackend(StubOpenFoam):
            def run(engine, args, case, log, cancel):
                command = args[0]
                if command == "refineMesh":
                    engine.commands.append(args)
                    self.assertIn("directions (tan1 tan2);", (case / "system/refineMeshDict").read_text())
                    self.assertIn("\n2\n(\n1\n2\n)", (case / "constant/polyMesh/sets/foamstudioAdapt").read_text())
                    return 0
                if command == "subsetMesh":
                    (case / "constant/polyMesh/boundary").write_text("obstacles\n{ type wall; nFaces 8; }\n")
                return super().run(args, case, log, cancel)

        base = PlanarMesh((0, 0, 0), (1, 0.3, 0.02), rectangles, ())
        refined = replace(base, rectangles=rectangles * 2)
        backend = LocalBackend()
        with patch("foamstudio.mesh.PlanarMesh.load", side_effect=[base, refined]):
            run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        self.assertEqual([args[0] for args in backend.commands],
                         ["blockMesh", "refineMesh", "topoSet", "subsetMesh", "checkMesh"])

    def test_snappy_section_preserves_patches_and_builds_a_closed_single_layer(self):
        project = Project.load(Path("examples/canal2d-snappy.foamstudio.json"))
        project = replace(project, mesh=replace(project.mesh, refinement=2, refine_band=0.012))
        self.assertIn("(120 24 4) simpleGrading", block_mesh_dict(project))

        class SlabBackend(StubOpenFoam):
            def run(engine, args, case, log, cancel):
                if args[0] == "pimpleFoam":
                    engine.commands.append(args)
                    control = (case / "system/controlDict").read_text()
                    start = float(re.search(r"\bstartTime\s+([^;]+);", control)[1])
                    mesh = case / "constant/polyMesh"
                    count = FittedMesh.load(mesh).count
                    if start:
                        self.assertGreater(count, 4)
                        self.assertIn("solid_1", patches(mesh / "boundary"))
                        self.assertEqual(len(patches(mesh / "boundary")["frontAndBack"]), 2 * count)
                        self.assertEqual(internal_values(case / f"{start:g}" / "p", "scalar", count), [2] * count)
                    instant = case / f"{start + .1:g}"
                    instant.mkdir()
                    velocity = [(3, 0, 0), (0, 0, 0), (0, 0, 0), (0, 0, 0)] if not start else [(1, 0, 0)] * count
                    (instant / "U").write_text(mapped_field("internalField uniform (0 0 0);\n", velocity, "vector"))
                    (instant / "p").write_text("internalField uniform 2;\n")
                    return 0
                if args[0] != "snappyHexMesh":
                    return super().run(args, case, log, cancel)
                engine.commands.append(args)
                dictionary = (case / "system/snappyHexMeshDict").read_text()
                self.assertIn("type searchableCylinder;", dictionary)
                self.assertIn("mode distance; levels ((0.012 2) (0.024 1));", dictionary)
                points = [(x, y, z) for z in (0, 0.04) for x, y in
                          ((0, 0), (1, 0), (1, .2), (0, .2), (.6, .06), (.7, .06), (.7, .14), (.6, .14))]
                front = [(i, i + 4, (i + 1) % 4 + 4, (i + 1) % 4) for i in range(4)]
                outer = [(i, (i + 1) % 4, (i + 1) % 4 + 8, i + 8) for i in range(4)]
                inner = [(i + 4, i + 12, (i + 1) % 4 + 12, (i + 1) % 4 + 4) for i in range(4)]
                boundary = []
                for i, name in enumerate(("lower", "outlet", "upper", "inlet")):
                    boundary.append(f"{name} {{ type wall; nFaces 1; startFace {i}; }}")
                boundary.extend(("solid_1 { type wall; nFaces 4; startFace 4; }",
                                 "front { type symmetryPlane; nFaces 4; startFace 8; }"))
                files = {
                    "points": ["(" + " ".join(map(str, point)) + ")" for point in points],
                    "faces": ["4(" + " ".join(map(str, face)) + ")" for face in outer + inner + front],
                    "owner": list(map(str, list(range(4)) * 3)),
                    "neighbour": [], "boundary": boundary,
                }
                mesh = case / "constant/polyMesh"
                for name, rows in files.items():
                    (mesh / name).write_text(f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n", encoding="ascii")
                return 0

        backend = SlabBackend()
        case = run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        mesh = case / "constant/polyMesh"
        self.assertTrue((case / "snappy3d-polyMesh/boundary").is_file())
        self.assertEqual([command[0] for command in backend.commands], ["blockMesh", "snappyHexMesh", "checkMesh"])
        self.assertEqual(FittedMesh.load(mesh).count, 4)
        self.assertEqual(len(patches(mesh / "boundary")["solid_1"]), 4)
        self.assertEqual(len(patches(mesh / "boundary")["frontAndBack"]), 8)
        points, faces, owner, neighbour = read_topology(mesh)
        self.assertEqual(set(z for _, _, z in points), {0, 0.02})
        self.assertEqual(len(neighbour), 4)
        for cell in range(4):
            edges = Counter()
            for index, face in enumerate(faces):
                if owner[index] != cell:
                    if index >= len(neighbour) or neighbour[index] != cell:
                        continue
                    face = face[::-1]
                edges.update(zip(face, face[1:] + face[:1]))
            self.assertTrue(edges)
            self.assertTrue(all(count == edges[b, a] == 1 for (a, b), count in edges.items()))
        quality = case / "quality.json"
        data = json.loads(quality.read_text(encoding="utf-8"))
        data.update(status="Reprovada", messages=["***Concave cells (using face planes) found"])
        quality.write_text(json.dumps(data), encoding="utf-8")
        backend.commands.clear()
        rebuilt = run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        self.assertEqual([command[0] for command in backend.commands], ["checkMesh"])
        self.assertEqual(FittedMesh.load(rebuilt / "constant/polyMesh").count, 4)
        flow = Flow(regime="transient", iterations=3, delta_t=.1, adaptive=True, adapt_interval=1,
                    adapt_passes=2, adapt_gradient=2, adapt_coarsen_gradient=0, adapt_refine_percent=50)
        adaptive = replace(project, flow=flow)
        adaptive.save(self.path)
        self.assertEqual(Project.load(self.path).flow, flow)
        backend.commands.clear()
        messages = []
        simulation, result = run_simulation(self.path, adaptive, backend, messages.append, threading.Event())
        self.assertIn("2 regiões refinadas", "".join(messages))
        self.assertEqual([command[0] for command in backend.commands], ["pimpleFoam", "checkMesh", "pimpleFoam", "pimpleFoam"])
        self.assertEqual(FittedMesh.load(simulation / "0.2/polyMesh").count,
                         result["metrics"]["Células no último quadro"])
        self.assertFalse((simulation / "0.3/polyMesh").exists())

    def test_run_preserves_previous_mesh_and_only_reports_matching_configuration(self):
        backend = StubOpenFoam()
        case = run_mesh(self.path, self.project, backend, lambda _: None, threading.Event())
        self.assertEqual(backend.commands, [["blockMesh"], ["checkMesh", "-constant", "-allTopology", "-allGeometry"]])
        self.assertEqual(Project.load(case / "input.json"), self.project)
        self.assertIn("Mesh OK.", (case / "checkMesh.log").read_text(encoding="utf-8"))
        second = run_mesh(self.path, self.project, backend, lambda _: None, threading.Event())
        self.assertNotEqual(case, second)
        self.assertTrue((case / "constant" / "polyMesh" / "boundary").is_file())
        selected, result = latest_report(self.path, self.project, "2606")
        self.assertEqual(selected, second)
        self.assertEqual(result["status"], "Aprovada")
        self.assertIsNone(latest_report(self.path, self.project, "2512"))
        self.assertIsNone(latest_report(self.path, Project("3D", Box(planar=False)), "2606"))

    def test_failure_and_cancel_do_not_publish_quality_report(self):
        backend = StubOpenFoam(fail=True)
        with self.assertRaisesRegex(RuntimeError, "blockMesh falhou"):
            run_mesh(self.path, self.project, backend, lambda _: None, threading.Event())
        self.assertEqual(backend.commands, [["blockMesh"]])
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaises(Cancelled):
            run_mesh(self.path, self.project, backend, lambda _: None, cancelled)
        self.assertIsNone(latest_report(self.path, self.project, "2606"))

    def test_simulation_reuses_approved_mesh_after_flow_parameters_change(self):
        backend = StubSolver()
        mesh_case = run_mesh(self.path, self.project, backend, lambda _: None, threading.Event())
        changed = Project(self.project.name, self.project.geometry, self.project.mesh,
                          Flow(inlet_speed=0.2, outlet_pressure=0.05))
        case, result = run_simulation(self.path, changed, backend, lambda _: None, threading.Event())
        self.assertEqual(backend.commands[-1], ["simpleFoam"])
        self.assertEqual(case.parent.parent, mesh_case)
        self.assertFalse((mesh_case / "0").exists())
        self.assertIn("value uniform (0.2 0 0)", (case / "0/U").read_text(encoding="ascii"))
        self.assertIn("frontAndBack { type empty; }", (case / "0/U").read_text(encoding="ascii"))
        self.assertIn("value uniform 0.05", (case / "0/p").read_text(encoding="ascii"))
        self.assertIn("simulationType laminar;", (case / "constant/turbulenceProperties").read_text(encoding="ascii"))
        self.assertEqual(result["time"], "45")
        self.assertTrue(result["converged"])
        self.assertAlmostEqual(result["metrics"]["|U| máximo (m/s)"], 0.13)
        self.assertEqual(result["metrics"]["Desequilíbrio de vazão (%)"], 0)
        self.assertEqual(result["residuals"]["p"], 3e-7)
        self.assertIn("45,1e-07,,,3e-07", (case / "residuals.csv").read_text(encoding="ascii"))
        self.assertEqual(latest_simulation(mesh_case, changed), (case, result))
        self.assertIsNone(latest_simulation(mesh_case, self.project))

    def test_simulation_requires_a_mesh_matching_the_geometry(self):
        with self.assertRaisesRegex(RuntimeError, "malha aprovada"):
            run_simulation(self.path, self.project, StubSolver(), lambda _: None, threading.Event())

    def test_graded_and_snappy_prepare_native_openfoam_inputs(self):
        obstacle = Solid("ellipse", "Obstáculo", 0.5, 0.1, 0.01, 0.1, 0.02)
        graded = replace(self.project, mesh=Resolution(20, 10, 1, method="graded", gx=4, gy=2),
                         solids=(obstacle,))
        case = self.path.parent / "graded"
        prepare_case(case, graded)
        self.assertIn("simpleGrading (4 2 1)", (case / "system/blockMeshDict").read_text())
        self.assertIn("searchableSurfaceToCell;", (case / "system/topoSetDict").read_text())
        self.assertTrue((case / "constant/triSurface/solid_1.stl").is_file())
        with self.assertRaisesRegex(ValueError, "3D"):
            prepare_case(case, replace(graded, mesh=replace(graded.mesh, method="snappy")))

        class SnappyBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args[0] != "snappyHexMesh":
                    return super().run(args, case, log, cancel)
                self.commands.append(args)
                (case / "constant/polyMesh/boundary").write_text("solid_1\n{ type wall; nFaces 10; }\n")
                return 0

        sphere = replace(obstacle, kind="sphere", y=0.5, z=0.5, a=0.15)
        snappy = Project("3D", Box(1, 1, 1, False), Resolution(12, 12, 12, "snappy", refinement=2),
                         solids=(sphere,))
        backend = SnappyBackend()
        case = run_mesh(self.path, snappy, backend, lambda _: None, threading.Event())
        self.assertEqual([args[0] for args in backend.commands], ["blockMesh", "snappyHexMesh", "checkMesh"])
        dictionary = (case / "system/snappyHexMeshDict").read_text()
        self.assertIn("solid_1 { type searchableSphere; centre (0.5 0.5 0.5); radius 0.15; }", dictionary)
        self.assertFalse((case / "constant/triSurface/solid_1.stl").exists())
        self.assertIn("level (2 2); patchInfo { type wall; }", dictionary)
        edges = Counter()
        for a, b, c in triangles(sphere, snappy.geometry):
            edges.update(((a, b), (b, c), (c, a)))
        self.assertTrue(all(count == 1 and edges[b, a] == 1 for (a, b), count in edges.items()))

    def test_transient_and_parallel_run_use_pimple_then_reconstruct(self):
        class ParallelBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args[0] not in ("mpirun", "reconstructPar"):
                    return super().run(args, case, log, cancel)
                self.commands.append(args)
                if args[0] == "mpirun":
                    log("Time = 0.15\nPCG: Solving for p, Initial residual = 1e-4, Final residual = 1e-8\n")
                else:
                    for time in ("0.05", "0.1", "0.15"):
                        frame = case / time
                        frame.mkdir()
                        (frame / "p").write_text("internalField uniform 0;\n", encoding="ascii")
                        (frame / "U").write_text("internalField uniform (0.1 0 0);\n", encoding="ascii")
                return 0

        backend = ParallelBackend()
        run_mesh(self.path, self.project, backend, lambda _: None, threading.Event())
        flow = Flow(regime="transient", delta_t=0.05, iterations=3, cores=2)
        with patch("foamstudio.simulation.os.cpu_count", return_value=4):
            case, result = run_simulation(self.path, replace(self.project, flow=flow), backend,
                                          lambda _: None, threading.Event())
        self.assertEqual(backend.commands[-3:], [
            ["decomposePar"], ["mpirun", "-np", "2", "pimpleFoam", "-parallel"], ["reconstructPar", "-noZero"],
        ])
        self.assertEqual(result["time"], "0.15")
        self.assertEqual(result["regime"], "transient")
        self.assertIn("PIMPLE", (case / "system/fvSolution").read_text())
        self.assertIn("default Euler;", (case / "system/fvSchemes").read_text())
        self.assertIn("writeInterval   1;", (case / "system/controlDict").read_text())
        self.assertIn("numberOfSubdomains 2;", (case / "system/decomposeParDict").read_text())
        self.assertEqual(read_residuals(case / "residuals.csv"), {0.15: {"p": 1e-4}})

    def test_parallel_transient_can_reconstruct_a_subset_or_only_the_final_time(self):
        class ParallelBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args[0] == "mpirun":
                    self.commands.append(args)
                    for rank in ("processor0", "processor1"):
                        for step in range(1, 13):
                            frame = case / rank / f"{step * .05:g}"
                            frame.mkdir(parents=True)
                            (frame / "U").write_text("internalField uniform (0.1 0 0);\n", encoding="ascii")
                            (frame / "p").write_text("internalField uniform 0;\n", encoding="ascii")
                    log("Time = 0.6\n")
                    return 0
                if args[0] == "reconstructPar":
                    self.commands.append(args)
                    times = ("0.6",) if "-latestTime" in args else args[args.index("-time") + 1].split(",")
                    for time in times:
                        shutil.copytree(case / "processor0" / time, case / time)
                    return 0
                return super().run(args, case, log, cancel)

        cancel = threading.Event()
        backend = ParallelBackend()
        run_mesh(self.path, self.project, backend, lambda _: None, cancel)
        for mode, times, args in (
            ("sample", ["0.05", "0.25", "0.4", "0.6"], ["-time", "0.05,0.25,0.4,0.6", "-noZero"]),
            ("latest", ["0.6"], ["-latestTime", "-noZero"]),
        ):
            with self.subTest(mode=mode), patch("foamstudio.simulation.os.cpu_count", return_value=4):
                flow = Flow(regime="transient", delta_t=.05, iterations=12, cores=2,
                            reconstruction=mode, reconstruction_frames=4)
                project = replace(self.project, flow=flow)
                project.save(self.path)
                self.assertEqual(Project.load(self.path).flow, flow)
                case, result = run_simulation(self.path, project, backend, lambda _: None, cancel)
                self.assertEqual(field_times(case), ["0", *times])
                self.assertEqual(result["reconstruction"], {"mode": mode, "frames": len(times)})
                self.assertEqual(backend.commands[-1], ["reconstructPar", *args])
                self.assertEqual(len(field_times(case / "processor1")), 12)
                output = self.path.parent / f"export-{mode}"
                export_result(case, output, "openfoam", backend, lambda _: None, cancel)
                self.assertEqual(len(field_times(output / "processor0")), 12)

    def test_adaptive_transient_maps_the_checkpoint_and_keeps_every_frame(self):
        def write_list(path, rows):
            path.write_text(f"{len(rows)}\n(\n" + "\n".join(map(str, rows)) + "\n)\n", encoding="ascii")

        def write_rectangles(mesh, rectangles):
            points, faces, owners = [], [], []
            for index, (x0, y0, x1, y1) in enumerate(rectangles):
                offset = len(points)
                points.extend(f"({x} {y} {z})" for z in (0, 0.02)
                              for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)))
                for face in ((1, 2, 6, 5), (0, 4, 7, 3), (0, 1, 5, 4),
                             (3, 7, 6, 2), (0, 3, 2, 1), (4, 5, 6, 7)):
                    faces.append("4(" + " ".join(str(offset + vertex) for vertex in face) + ")")
                    owners.append(index)
            if len(rectangles) == 2:
                del faces[7]
                del owners[7]
            write_list(mesh / "points", points)
            write_list(mesh / "faces", faces)
            write_list(mesh / "owner", owners)
            write_list(mesh / "neighbour", [1] if len(rectangles) == 2 else [])

        class AdaptiveBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                mesh = case / "constant/polyMesh"
                if args[0] == "blockMesh":
                    code = super().run(args, case, log, cancel)
                    write_rectangles(mesh, ((0, 0, .5, .2), (.5, 0, 1, .2)))
                    return code
                control = (case / "system/controlDict").read_text()
                start = float(re.search(r"\bstartTime\s+([^;]+);", control)[1])
                stop = float(re.search(r"\bendTime\s+([^;]+);", control)[1])
                current = case / f"{start:g}"
                if args[0] == "refineMesh":
                    self.commands.append(args)
                    self_test.assertIn("\n1\n(\n0\n)", (mesh / "sets/foamstudioAdapt").read_text())
                    write_rectangles(mesh, ((0, 0, .25, .1), (.5, 0, 1, .2), (.25, 0, .5, .1),
                                            (0, .1, .25, .2), (.25, .1, .5, .2)))
                    (current / "polyMesh").mkdir()
                    write_list(current / "polyMesh/cellMap", [0, 1, 0, 0, 0])
                    return 0
                if args[0] in ("pimpleFoam", "mpirun"):
                    self.commands.append(args)
                    count = PlanarMesh.load(mesh).count
                    if start:
                        from foamstudio.solution_results import internal_values
                        self_test.assertEqual(internal_values(current / "p", "scalar", count), [1, 2, 1, 1, 1])
                        self_test.assertFalse((current / "phi").exists())
                    for index in range(round(start * 10) + 1, round(stop * 10) + 1):
                        stamp = f"{index / 10:g}"
                        instant = (case / "processor0" if args[0] == "mpirun" else case) / stamp
                        instant.mkdir(parents=True)
                        u = "nonuniform List<vector> 2((0 0 0)(1 0 0))" if not start else "uniform (1 0 0)"
                        p = "nonuniform List<scalar> 2(1 2)" if not start else "uniform 2"
                        (instant / "U").write_text(f"internalField {u};\n", encoding="ascii")
                        (instant / "p").write_text(f"internalField {p};\n", encoding="ascii")
                        (instant / "phi").touch()
                        log(f"Time = {stamp}\nPCG: Solving for p, Initial residual = 1e-4, Final residual = 1e-8\n")
                    return 0
                if args[0] == "reconstructPar":
                    self.commands.append(args)
                    rank = case / "processor0"
                    times = field_times(rank)
                    selected = times[-1:] if "-latestTime" in args else args[args.index("-time") + 1].split(",")
                    for time in selected:
                        shutil.copytree(rank / time, case / time)
                    return 0
                return super().run(args, case, log, cancel)

        self_test = self
        flow = Flow(regime="transient", iterations=4, delta_t=.1, adaptive=True, adapt_interval=2, adapt_passes=1)
        project = replace(self.project, mesh=Resolution(2, 1, 1), flow=flow)
        backend = AdaptiveBackend()
        run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        case, result = run_simulation(self.path, project, backend, lambda _: None, threading.Event())
        self.assertEqual(field_times(case), ["0", "0.1", "0.2", "0.3", "0.4"])
        self.assertFalse((case / "0.2/polyMesh").exists())
        self.assertEqual(PlanarMesh.load(case / "0.3/polyMesh").count, 5)
        self.assertEqual(result["metrics"]["Células no último quadro"], 5)
        self.assertEqual(set(read_residuals(case / "residuals.csv")), {.1, .2, .3, .4})
        parallel = replace(project, flow=replace(flow, cores=2, reconstruction="latest"))
        with patch("foamstudio.simulation.os.cpu_count", return_value=4):
            case, result = run_simulation(self.path, parallel, backend, lambda _: None, threading.Event())
        self.assertEqual(field_times(case), ["0", "0.4"])
        self.assertEqual(result["reconstruction"], {"mode": "latest", "frames": 1})
        self.assertEqual(PlanarMesh.load(case / "0.4/polyMesh").count, 5)
        self.assertEqual(field_times(case / "decomposed/ate_0.2/processor0"), ["0.1", "0.2"])
        self.assertEqual(field_times(case / "decomposed/ate_0.4/processor0"), ["0.3", "0.4"])

    @unittest.skipUnless(os.name == "nt", "Windows path length regression")
    def test_adaptive_cleanup_removes_openfoam_monitors_with_long_windows_paths(self):
        case = self.path.parent.resolve()
        case /= "s" * (205 - len(str(case)) - 1)
        case.mkdir()
        with adaptive_directory(case, "adaptive-") as stage:
            self.assertEqual(stage.parent, case)
            monitor = stage / "postProcessing/pressure_fsMonitorOutlet/0/surfaceFieldValue.dat"
            self.assertGreater(len(str(monitor)), 260)
            long_monitor = Path("\\\\?\\" + str(monitor))
            long_monitor.parent.mkdir(parents=True)
            long_monitor.write_text("0.05 0\n", encoding="ascii")
        self.assertFalse(stage.exists())

    def test_gmsh_transient_refines_and_coarsens_with_periodic_faces(self):
        flow = Flow(regime="transient", iterations=3, delta_t=.1, adaptive=True, adapt_interval=1,
                    adapt_passes=2, adapt_gradient=2, adapt_coarsen_gradient=.5)
        project = replace(self.project, flow=flow, mesh=Resolution(method="gmsh"),
                          boundaries=BoundaryRoles(("inlet", "outlet", "cyclic", "cyclic", "wall", "wall")))
        points = [(0, 0), (1, 0), (1, .2), (0, .2)]
        base_cells = [(0, 1, 2), (0, 2, 3)]
        sides = {(0, 1): "lower", (1, 2): "outlet", (2, 3): "upper", (0, 3): "inlet"}
        types = {name: role for name, role, _ in project.boundary_specs()}
        self_test = self

        class AdaptiveBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args != ["pimpleFoam"]:
                    return super().run(args, case, log, cancel)
                self.commands.append(args)
                control = (case / "system/controlDict").read_text()
                stamp = float(re.search(r"\bstartTime\s+([^;]+);", control)[1])
                mesh = case / "constant/polyMesh"
                fitted = FittedMesh.load(mesh)
                spans = patches(mesh / "boundary")
                self_test.assertEqual(fitted.count, 6 if stamp == .1 else 2)
                self_test.assertEqual(len(spans["lower"]), len(spans["upper"]))
                self_test.assertEqual(len(spans["frontAndBack"]), 2 * fitted.count)
                if stamp:
                    current = case / f"{stamp:g}"
                    self_test.assertFalse((current / "phi").exists())
                    pressure = internal_values(current / "p", "scalar", fitted.count)
                    integral = sum(value * abs(signed_area(polygon))
                                   for value, polygon in zip(pressure, fitted.polygons))
                    self_test.assertAlmostEqual(integral, .4)
                    if stamp == .2:
                        self_test.assertEqual(pressure, [2, 2])
                instant = case / f"{stamp + .1:g}"
                instant.mkdir()
                velocity = [(0, 0, 0), (3, 0, 0)] if not stamp else [(1, 0, 0)] * fitted.count
                pressure = [1, 3] if not stamp else [2] * fitted.count
                if stamp:
                    # A nonuniform checkpoint with a known area-weighted mean of 2 per base cell.
                    pressure = [2] * fitted.count
                    if stamp == .1:
                        pressure[:4] = [0, 1, 3, 4]
                for name, values, kind in (("U", velocity, "vector"), ("p", pressure, "scalar")):
                    (instant / name).write_text(mapped_field("internalField uniform 0;\n", values, kind))
                (instant / "phi").touch()
                return 0

        cancel = threading.Event()
        backend = AdaptiveBackend()
        with patch("foamstudio.mesh.generate_gmsh", side_effect=lambda project, case, output, header, *_:
                   write_planar(project, output, header, points, base_cells, sides, types)):
            run_mesh(self.path, project, backend, lambda _: None, cancel)
        case, result = run_simulation(self.path, project, backend, lambda _: None, cancel)
        self.assertEqual(field_times(case), ["0", "0.1", "0.2", "0.3"])
        self.assertEqual(FittedMesh.load(case / "0.2/polyMesh").count, 6)
        self.assertEqual(FittedMesh.load(case / "0.3/polyMesh").count, 2)
        self.assertEqual(result["metrics"]["Células no último quadro"], 2)
        self.assertEqual([command[0] for command in backend.commands], ["checkMesh", "pimpleFoam"] * 3)

    def test_all_turbulence_models_write_steady_and_transient_cases(self):
        mesh_case = run_mesh(self.path, self.project, StubOpenFoam(), lambda _: None, threading.Event())
        # Compatibility coverage for the five models already stored in projects.
        for model in ('ke','ko','sst','rng','realizable'):
            foam_name=RAS_MODELS[model]
            for suffix, solver, algorithm in (("", "simpleFoam", "SIMPLE"), ("_transient", "pimpleFoam", "PIMPLE")):
                regime = model + suffix
                with self.subTest(regime=regime):
                    case = self.path.parent / regime
                    project = replace(self.project, flow=Flow(regime=regime))
                    project.save(self.path)
                    prepare_simulation(case, mesh_case, Project.load(self.path))
                    field = "omega" if model in ("ko", "sst") else "epsilon"
                    self.assertTrue((case / "0" / field).is_file())
                    self.assertIn(f"RASModel {foam_name};", (case / "constant/turbulenceProperties").read_text())
                    self.assertIn(solver, (case / "system/controlDict").read_text())
                    self.assertIn(algorithm, (case / "system/fvSolution").read_text())
                    schemes = (case / "system/fvSchemes").read_text()
                    self.assertIn(f"div(phi,{field})", schemes)
                    self.assertIn("wallDist\n{\n    method meshWave;", schemes)
                    control = (case / "system/controlDict").read_text()
                    if suffix:
                        self.assertIn("adjustTimeStep  yes;", control)
                        self.assertIn("maxCo           0.5;", control)
                        self.assertIn("writeControl    adjustableRunTime;", control)
                        self.assertIn("pressureInletOutletVelocity", (case / "0/U").read_text())
                        self.assertIn("outlet { type inletOutlet;", (case / "0" / field).read_text())
                    else:
                        self.assertNotIn("adjustTimeStep", control)

    def test_urans_accepts_variable_substeps_but_requires_final_output(self):
        class UransBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args[0] != "pimpleFoam":
                    return super().run(args, case, log, cancel)
                log("Courant Number mean: 1 max: 600\ndeltaT = 0.000008\nTime = 0.000008\n")
                for time in self.frames:
                    frame = case / time
                    frame.mkdir()
                    (frame / "U").write_text("internalField uniform (0.1 0 0);\n")
                    (frame / "p").write_text("internalField uniform 0;\n")
                return 0

        backend = UransBackend()
        cancel = threading.Event()
        project = replace(self.project, flow=Flow(regime="sst_transient", delta_t=.01, iterations=2))
        run_mesh(self.path, project, backend, lambda _: None, cancel)
        backend.frames = ("0.0099999999", "0.02")
        case, result = run_simulation(self.path, project, backend, lambda _: None, cancel)
        self.assertEqual(result["time"], "0.02")
        self.assertIn("writeInterval   0.01;", (case / "system/controlDict").read_text())
        backend.frames = ("0.01",)
        with self.assertRaisesRegex(RuntimeError, "Esperado: 0.02"):
            run_simulation(self.path, project, backend, lambda _: None, cancel)
        fixed = replace(project, flow=replace(project.flow, max_courant=0))
        backend.frames = ("0.01", "0.02")
        case, _ = run_simulation(self.path, fixed, backend, lambda _: None, cancel)
        self.assertNotIn("adjustTimeStep", (case / "system/controlDict").read_text())

    def test_sst_writes_fields_for_all_boundary_types_and_gpu_solver_controls(self):
        mesh_case = run_mesh(self.path, self.project, StubOpenFoam(), lambda _: None, threading.Event())
        case = self.path.parent / "sst"
        flow = Flow(regime="sst", use_gpu=True)
        prepare_simulation(case, mesh_case, replace(self.project, flow=flow))
        for name, wall in (("k", "kqRWallFunction"), ("omega", "omegaWallFunction"), ("nut", "nutkWallFunction")):
            field = (case / "0" / name).read_text()
            self.assertIn(f"lower {{ type {wall};", field)
            self.assertIn("frontAndBack { type empty; }", field)
        self.assertIn("RASModel kOmegaSST;", (case / "constant/turbulenceProperties").read_text())
        self.assertIn("solver GAMG; smoother twoStageGaussSeidel;", (case / "system/fvSolution").read_text())
        with self.assertRaisesRegex(ValueError, "GPU"):
            run_simulation(self.path, replace(self.project, flow=flow), StubOpenFoam(),
                           lambda _: None, threading.Event())

    def test_obstacle_actions_and_periodic_boundary_in_the_native_mesh_pipeline(self):
        class ObstacleBackend(StubOpenFoam):
            def run(self, args, case, log, cancel):
                if args[0] in ("topoSet", "subsetMesh"):
                    self.commands.append(args)
                    if args[0] == "subsetMesh":
                        (case / "constant/polyMesh/boundary").write_text(
                            "obstacles\n{ type patch; nFaces 2; startFace 0; }\n", encoding="ascii")
                    return 0
                return super().run(args, case, log, cancel)

        solid = Solid("circle", "Obstáculo", 0.5, 0.1, 0, 0.03)
        periodic = BoundaryRoles().update(2, "cyclic")
        project = Project("Poroso", self.project.geometry, Resolution(60, 20, 1), solids=(solid,), boundaries=periodic)
        project.save(self.path)
        self.assertEqual(Project.load(self.path), project)
        self.assertIn("type cyclic; neighbourPatch upper", block_mesh_dict(project))
        self.assertIn("action subtract; source cylinderToCell;", topo_set_dict(project))
        backend = ObstacleBackend()
        case = run_mesh(self.path, project, backend, lambda _: None, threading.Event())
        self.assertEqual([args[0] for args in backend.commands], ["blockMesh", "topoSet", "subsetMesh", "checkMesh"])
        self.assertIn("type wall;", (case / "constant/polyMesh/boundary").read_text(encoding="ascii"))
        self.assertFalse(project.same_mesh(self.project))

    def test_reversed_inlet_normal_and_cyclic_fields_follow_selected_faces(self):
        roles = BoundaryRoles(("outlet", "inlet", "cyclic", "cyclic", "wall", "wall"))
        project = Project("Canal", self.project.geometry, self.project.mesh, boundaries=roles)
        mesh_case = run_mesh(self.path, project, StubSolver(), lambda _: None, threading.Event())
        solve_case = mesh_case / "setup"
        prepare_simulation(solve_case, mesh_case, project)
        velocity = (solve_case / "0/U").read_text(encoding="ascii")
        pressure = (solve_case / "0/p").read_text(encoding="ascii")
        self.assertIn("outlet { type fixedValue; value uniform (-0.1 0 0); }", velocity)
        self.assertIn("inlet { type fixedValue; value uniform 0; }", pressure)
        self.assertIn("lower { type cyclic; }", velocity)
        self.assertIn("upper { type cyclic; }", pressure)


class QualityTests(unittest.TestCase):
    def test_reads_measured_counts_and_metrics(self):
        quality = parse_check_mesh(CASE_LOG, 0)
        self.assertEqual(quality.status, "Aprovada")
        self.assertEqual(quality.metrics["Células"], 12)
        self.assertEqual(quality.cell_types["Hexaedros"], 12)
        self.assertEqual(quality.metrics["Volume mínimo (m³)"], 3.3e-4)
        self.assertEqual(quality.metrics["Determinante mínimo"], 0.95)
        self.assertEqual(quality.metrics["Peso de face mínimo"], 0.5)
        self.assertEqual(quality.metrics["Razão de volume mínima"], 0.97)

    def test_distinguishes_warnings_failed_checks_and_incomplete_output(self):
        self.assertEqual(parse_check_mesh("*There are warped faces.\nMesh OK.", 0).status,
                         "Aprovada com advertências")
        self.assertEqual(parse_check_mesh("*** Negative volume\nFailed 1 mesh checks.", 0).status, "Reprovada")
        self.assertEqual(parse_check_mesh("Running checkMesh", 0).status, "Indeterminada")
        self.assertEqual(parse_check_mesh("FOAM FATAL", 1).status, "Indeterminada")

    def test_environment_warning_does_not_change_mesh_quality(self):
        warning = "--> FOAM Warning : allowSystemOperations : Allowing user-supplied system call operations.\n"
        result = parse_check_mesh(warning + CASE_LOG, 0)
        self.assertEqual(result.status, "Aprovada")
        self.assertFalse(result.messages)


class AnalysisTests(unittest.TestCase):
    def test_solver_monitors_keep_initial_and_last_residuals_and_signed_flows(self):
        monitor = SolverHistory(density=1000)
        for line in (
            "Courant Number mean: 0.04 max: 0.51",
            "Time = 0.01",
            "GAMG: Solving for p, Initial residual = 0.3, Final residual = 0.02, No Iterations 3",
            "GAMG: Solving for p, Initial residual = 0.02, Final residual = 1e-7, No Iterations 5",
            "time step continuity errors : sum local = 1e-4, global = -2e-6, cumulative = -2e-6",
            "surfaceFieldValue pressure_fsMonitorInlet write:",
            "    areaAverage(inletA) of p = 0.003",
            "surfaceFieldValue pressure_fsMonitorOutlet write:",
            "    areaAverage(fsMonitorOutlet) of p = 0.001",
            "    sum(fsMonitorOutlet) of phi = 9e-6",
            "surfaceFieldValue flow_fsMonitorInlet write:",
            "    sum(inletA) of phi = -1e-5",
            "Courant Number mean: 0.02 max: 0.29",
            "Time = 0.02",
        ):
            monitor.add(line)
        self.assertEqual(monitor.rows[.01], {"p": .3})
        self.assertEqual(monitor.final[.01], {"p": 1e-7})
        self.assertEqual(monitor.courant[.01], {"Médio": .04, "Máximo": .51})
        self.assertEqual(monitor.courant[.02]["Máximo"], .29)
        self.assertEqual(monitor.continuity[.01]["Global"], -2e-6)
        self.assertEqual(monitor.pressure[.01]["Δp"], 2.)
        self.assertEqual(monitor.flux[.01], {"Entrada": 1e-5, "Saída": 9e-6})
        self.assertAlmostEqual(monitor.imbalance[.01]["Desequilíbrio"], 10.)

    def test_solver_monitors_read_openfoam_tables_when_log_data_is_missing(self):
        with TemporaryDirectory() as directory:
            case = Path(directory)
            for role, pressure, flux in (("Inlet", .01, -1e-4), ("Outlet", .002, 1e-4)):
                for kind, value in (("pressure", pressure), ("flow", flux)):
                    table = case / "postProcessing" / f"{kind}_fsMonitor{role}" / "0" / "surfaceFieldValue.dat"
                    table.parent.mkdir(parents=True)
                    table.write_text(f"# Time sample\n0.1 {value}\n", encoding="ascii")
            monitor = load_solver_history(case, Flow(density=500))
            self.assertEqual(monitor.pressure[.1]["Δp"], 4.)
            self.assertEqual(monitor.imbalance[.1]["Desequilíbrio"], 0.)

    def setUp(self):
        Path("workspace").mkdir(exist_ok=True)

    def test_split_transition_polygon_keeps_wall_edges_and_area(self):
        points = ((0, 0), (1, 0), (1 - 1e-8, .5), (1, 1), (0, 1), (0, .5))
        labels = tuple(range(len(points)))
        self.assertFalse(face_planes_ok(points))
        parts = split_cell(labels, points)
        self.assertEqual(len(parts), 2)
        polygons = [tuple(points[i] for i in part) for part in parts]
        self.assertTrue(all(face_planes_ok(poly) for poly in polygons))
        self.assertAlmostEqual(signed_area(points), sum(signed_area(poly) for poly in polygons))
        edges = Counter(edge for part in parts for edge in perimeter(part))
        exterior = {edge for edge in edges if edge[::-1] not in edges}
        self.assertEqual(exterior, set(perimeter(labels)))

    def test_fitted_mesh_reads_actual_curvilinear_cell_corners_in_owner_order(self):
        with TemporaryDirectory(dir=Path("workspace")) as directory:
            mesh = Path(directory)
            points = [(x, y, z) for z in (0, 0.02) for x, y in ((0, 0), (1, 0), (0.8, 1), (0, 1), (2, 0), (2, 1))]
            (mesh / "points").write_text("12\n(\n" + "\n".join(f"({x} {y} {z})" for x, y, z in points) + "\n)\n")
            (mesh / "faces").write_text("3\n(\n4(1 2 8 7)\n4(1 2 5 4)\n4(0 3 2 1)\n)\n")
            (mesh / "owner").write_text("3\n(\n0\n1\n0\n)\n")
            (mesh / "neighbour").write_text("1\n(\n1\n)\n")
            fitted = FittedMesh.load(mesh)
            self.assertEqual(fitted.count, 2)
            self.assertEqual(fitted.polygons[0], ((0, 0), (0, 1), (0.8, 1), (1, 0)))
            self.assertEqual(fitted.polygons[1], ((1, 0), (0.8, 1), (2, 1), (2, 0)))

    def test_grid_places_cell_labels_into_the_correct_z_layers(self):
        with TemporaryDirectory(dir=Path("workspace")) as directory:
            case = Path(directory)
            mesh = case / "constant" / "polyMesh"
            mesh.mkdir(parents=True)
            points = [f"({x} {y} {z})" for z in range(3) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
            faces = [
                "4(4 5 6 7)", "4(8 9 10 11)", "4(4 5 9 8)", "4(5 6 10 9)",
                "4(6 7 11 10)", "4(7 4 8 11)", "4(0 1 2 3)", "4(0 1 5 4)",
                "4(1 2 6 5)", "4(2 3 7 6)", "4(3 0 4 7)",
            ]
            for name, values in {
                "points": points, "faces": faces, "owner": ["0"] * 6 + ["1"] * 5, "neighbour": ["1"],
            }.items():
                lines = "\n".join(values)
                (mesh / name).write_text(f"{len(values)}\n(\n{lines}\n)\n", encoding="ascii")
            project = Project("Caixa", Box(1, 1, 2, False), Resolution(1, 1, 2))
            grid = Grid.load(case, project)
            (case / "8").mkdir()
            (case / "8/U").write_text("internalField nonuniform List<vector> 2((3 4 0)(0 2 0));\n",
                                      encoding="ascii")
            magnitude = field_data(case, "8", grid, "|U|")
            self.assertEqual(grid.slice(magnitude, 0), [2])
            self.assertEqual(grid.slice(magnitude, 1), [5])
            self.assertEqual(grid.slice(field_data(case, "8", grid, "Uy"), 1), [4])

    def test_residual_history_matches_live_and_saved_iterations(self):
        tracker = ResidualHistory()
        tracker.add("Time = 107")
        tracker.add("DICPCG: Solving for p, Initial residual = 5e-8, Final residual = 7e-9")
        tracker.add("DICPCG: Solving for p, Initial residual = 7e-9, Final residual = 0")
        with TemporaryDirectory(dir=Path("workspace")) as directory:
            csv_path = Path(directory) / "residuals.csv"
            csv_path.write_text("iteration,Ux,Uy,Uz,p\n107,,,,5e-8\n", encoding="ascii")
            self.assertEqual(tracker.rows, read_residuals(csv_path))

    def test_wheel_zoom_preserves_the_point_under_the_mouse(self):
        camera = Camera()
        camera.pan(17, 23)
        point = (60, 110)
        centre = (240, 160)
        local = tuple(p - c - offset for p, c, offset in zip(point, centre, camera.offset))
        camera.zoom(*point, centre, 3)
        positioned = tuple(c + offset + x * camera.scale for c, offset, x in zip(centre, camera.offset, local))
        for before, after in zip(point, positioned):
            self.assertAlmostEqual(before, after)


class BridgeTests(unittest.TestCase):
    def test_bridge_uses_explicit_release_or_default(self):
        self.assertEqual(OpenFoam()._command("probe")[-3:], ["probe", "2606", "auto"])
        custom = OpenFoam("Ubuntu", "/example/OpenFOAM-v2512/etc/bashrc", "2512")
        self.assertEqual(custom._command("run", "blockMesh")[-4:],
                         ["run", "2512", custom.bashrc, "blockMesh"])
        with self.assertRaises(ValueError):
            OpenFoam(version="2513")

    def test_wsl_path_keeps_spaces_and_unicode(self):
        path = PureWindowsPath(r"D:\Lsnfoam\Projeto ç\foo")
        self.assertEqual(wsl_path(path), "/mnt/d/Lsnfoam/Projeto ç/foo")
        with self.assertRaises(ValueError):
            wsl_path(PureWindowsPath(r"\missing-path"))

    def test_decode_wsl_output(self):
        message = "Acesso negado.\nVersão: 2.5.9"
        for encoding in ("utf-8", "utf-16", "utf-16-le"):
            self.assertEqual(decode_output(message.encode(encoding)), message)

    def test_supervisor_passes_safe_case_path_directly(self):
        case = "/mnt/d/Lsnfoam/workspace/channel-cases/run"
        with patch("foamstudio.supervise.supervise", return_value=0) as child:
            self.assertEqual(run_supervisor(["blockMesh", "-case", case]), 0)
        child.assert_called_once_with(["blockMesh", "-case", case], cwd=case)

    def test_supervisor_aliases_paths_openfoam_might_rewrite(self):
        case = "/mnt/d/Lsnfoam/workspace/Release 0.12/Canal retangular.foamstudio-cases/run"
        workspace = Path("workspace")
        workspace.mkdir(exist_ok=True)
        temp = TemporaryDirectory(dir=workspace)
        alias = Path(temp.name) / "case"
        with (
            patch("foamstudio.supervise.tempfile.TemporaryDirectory", return_value=temp) as temporary,
            patch.object(Path, "symlink_to", autospec=True) as link,
            patch("foamstudio.supervise.supervise", return_value=130) as child,
        ):
            self.assertEqual(run_supervisor(["checkMesh", "-case", case, "-allGeometry"]), 130)
        temporary.assert_called_once_with(prefix="foamstudio-", dir="/tmp")
        link.assert_called_once_with(alias, case, target_is_directory=True)
        child.assert_called_once_with(["checkMesh", "-case", str(alias), "-allGeometry"], cwd=temp.name)
        self.assertFalse(alias.parent.exists())

    def test_supervisor_sets_physical_and_logical_working_directory(self):
        cwd = "/tmp/foamstudio-test"
        command = ["checkMesh", "-case", cwd + "/case", "-constant"]
        with (
            patch.dict(os.environ, {"PWD": "/mnt/d/Lsnfoam/workspace/Release 0.12"}),
            patch("foamstudio.supervise.selectors.DefaultSelector"),
            patch("foamstudio.supervise.subprocess.Popen") as spawn,
        ):
            spawn.return_value.poll.return_value = 0
            self.assertEqual(supervise(command, cwd=cwd), 0)
        self.assertEqual(spawn.call_args.kwargs["cwd"], cwd)
        self.assertEqual(spawn.call_args.kwargs["env"]["PWD"], cwd)


if __name__ == "__main__":
    unittest.main()
