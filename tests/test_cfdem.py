import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from xml.etree import ElementTree

from foamstudio.cfdem import (paraview_case, particle_positions, particle_trajectory, prepare_smoke,
                             reconstruct_cfdem_sample, run_profile, run_smoke, summarize_smoke)
from foamstudio.cfdem_case import CoupledBox
from foamstudio.cfdem_project import prepare_coupled_project
from foamstudio.cfdem_sizing import coupling_regime, dem_sizing
from foamstudio.geometry_script import run_particle_script
from foamstudio.gmsh_import import write_2d
from foamstudio.mesh import dictionary_header
from foamstudio.project import Box, DemSettings, Flow, Project, Resolution, write_json


class CfdemSmokeTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(dir=".")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.tutorial = self.root / "tutorial"
        for path, text in {
            "DEM/in.liggghts_run": "boundary f f f\nfix gravi all gravity 9.81 vector 0 -1 0\ntimestep 0.00001\ncreate_atoms 1 single 0.05 0.025 0.05 units box\n"
                                   "set group all diameter 0.0001 density 3000\n"
                                   "region reg block 0 0.1 0 0.1 0 0.1 units box\n"
                                   "fix xwalls1 all wall/gran model hertz tangential history primitive type 1 xplane 0\n"
                                   "neighbor 0.003 bin\nneigh_modify delay 0 binsize 0.01\n"
                                   "fix cfd all couple/cfd couple_every 100 mpi\n"
                                   "fix cfd2 all couple/cfd/force\n"
                                   "variable vx equal vx[1]\nvariable vy equal vy[1]\nvariable vz equal vz[1]\n"
                                   "fix extra all print 100 \"${time} ${vx} ${vy} ${vz}\" screen no\n",
            "CFD/system/controlDict": "application cfdemSolverPiso;\ndeltaT 0.001;\nendTime 0.15;\n"
                                      "writeControl adjustableRunTime;\nwriteInterval 0.05;\nrunTimeModifiable yes;\n",
            "CFD/system/blockMeshDict": "hex (0 1 2 3 4 5 6 7) (4 20 4) simpleGrading (1 1 1)\n",
            "CFD/system/decomposeParDict": "numberOfSubdomains 2;\n",
            "CFD/0/U": "internalField uniform (0 0 0);\nboundaryField\n{\n}\n",
            "CFD/constant/couplingProperties": "couplingInterval 100;\ndataExchangeModel twoWayMPI;\n"
                                              "voidFractionModel divided;\nimplicitCoupleProps\n{}\n",
            "CFD/processor0/0/U": "result from an old run\n",
            "IB/couplingProperties": "couplingInterval 100;\nvoidFractionModel IB;\nlocateModel engineIB;\nIOModel basicIO;\n"
                                     "forceModels (ShirgaonkarIB ArchimedesIB);\nIBProps { maxCellsPerParticle 1000; }\n",
            "IB/phiIB": "internalField uniform 0;\nboundaryField {}\n",
        }.items():
            file = self.tutorial / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="ascii")
        self.case = self.root / "case"

    def test_prepares_only_inputs_and_limits_the_run_to_five_exchanges(self):
        original = (self.tutorial / "CFD/system/controlDict").read_bytes()
        prepare_smoke(self.tutorial, self.case)
        control = (self.case / "CFD/system/controlDict").read_text()
        self.assertIn("endTime 0.005;", control)
        self.assertIn("writeInterval 5;", control)
        self.assertEqual((self.tutorial / "CFD/system/controlDict").read_bytes(), original)
        self.assertFalse((self.case / "CFD/processor0").exists())
        data = json.loads((self.case / "cfdem-input.json").read_text())
        self.assertEqual((data["cells"], data["ranks"], data["dem_steps"]), (320, 2, 500))
        with self.assertRaises(FileExistsError):
            prepare_smoke(self.tutorial, self.case)

    def test_result_requires_cfd_and_dem_at_the_same_final_time(self):
        prepare_smoke(self.tutorial, self.case)
        config = json.loads((self.case / "cfdem-input.json").read_text())
        cfd = self.case / "CFD/0.005"
        cfd.mkdir()
        for field in ("U", "p", "voidfraction"):
            (cfd / field).touch()
        velocity = self.case / "DEM/post/velocity.txt"
        velocity.parent.mkdir()
        velocity.write_text("# time vx vy vz\n0.004 0 -0.01 0\n", encoding="ascii")
        with self.assertRaisesRegex(RuntimeError, "tempo final"):
            summarize_smoke(self.case, config, .2)
        self.assertFalse((self.case / "cfdem-result.json").exists())
        velocity.write_text("# time vx vy vz\n0.005 0 -0.02 0\n", encoding="ascii")
        result = summarize_smoke(self.case, config, .2)
        self.assertEqual(result["particle_velocity_m_s"], [0, -.02, 0])
        self.assertEqual(result["cfd_output"], "0.005")

    def test_configures_particle_in_the_new_case_only(self):
        dem = Path("DEM/in.liggghts_run")
        original = (self.tutorial / dem).read_bytes()
        prepare_smoke(self.tutorial, self.case, 3, diameter=0.00012, density=2500, record_frames=True)
        self.assertIn("diameter 0.00012 density 2500", (self.case / dem).read_text())
        self.assertEqual((self.tutorial / dem).read_bytes(), original)
        self.assertIn("writeInterval 1;", (self.case / "CFD/system/controlDict").read_text())
        data = json.loads((self.case / "cfdem-input.json").read_text())
        self.assertEqual((data["diameter_m"], data["particle_density_kg_m3"], data["exchanges"]),
                         (0.00012, 2500, 3))

    def test_reads_particle_from_owning_rank_at_the_correct_time(self):
        cfd = self.case / "CFD"
        for rank, body in ((0, "0\n(\n)\n"), (1, "1\n(\n( 5e-2 0.0248867 0.05 ) 0\n)\n")):
            path = cfd / f"processor{rank}/0.005/lagrangian/particleCloud/positions"
            path.parent.mkdir(parents=True)
            path.write_text("FoamFile\n{format ascii; object positions;}\n" + body, encoding="ascii")
        self.assertEqual(particle_positions(cfd, ["0", "0.005"]), {"0.005": ((0.05, 0.0248867, 0.05),)})

    def test_builds_planar_channel_with_physical_dem_thickness(self):
        setup = CoupledBox(Box(.05, .02, .003, True), Resolution(10, 8, 4), 0, .02, False)
        prepare_smoke(self.tutorial, self.case, diameter=.0001, density=3000, setup=setup)
        cfd = self.case / "CFD"
        mesh = (cfd / "system/blockMeshDict").read_text()
        velocity = (cfd / "0/U").read_text()
        dem = (self.case / "DEM/in.liggghts_run").read_text()
        self.assertIn("(10 8 1)", mesh)
        self.assertIn("frontAndBack { type empty;", mesh)
        self.assertIn("frontAndBack { type empty;", velocity)
        self.assertIn("uniform (0.02 0 0)", velocity)
        self.assertIn("create_atoms 1 single 0.025 0.01 0.0015", dem)
        self.assertIn("zplane 0.003", dem)
        self.assertNotIn("xplane", dem)
        self.assertIn("centreProps", (cfd / "constant/couplingProperties").read_text())

    def test_builds_turbulent_column_with_vertical_inlet(self):
        setup = CoupledBox(Box(.05, .02, .01, False), Resolution(10, 8, 4), 1, .02, True)
        prepare_smoke(self.tutorial, self.case, diameter=.0001, density=3000, setup=setup)
        cfd = self.case / "CFD"
        self.assertIn("lower { type fixedValue; value uniform (0 0.02 0)", (cfd / "0/U").read_text())
        self.assertIn("RASModel kEpsilon", (cfd / "constant/turbulenceProperties").read_text())
        for field in ("k", "epsilon", "nut"):
            self.assertTrue((cfd / "0" / field).is_file())

    def test_reuses_imported_cfd_mesh_fields_and_project_settings(self):
        source = self.root / "mesh"
        mesh = source / "constant/polyMesh"
        project = Project("Canal", Box(1, .5, .01), Resolution(method="external"),
                          Flow(regime="ke_transient", cores=2, iterations=5, delta_t=.001, max_courant=0,
                               inlet_speed=.2, density=900),
                          external={"dimension": 2, "name": "canal.msh", "data": "test", "scale": 1},
                          dem=DemSettings(120, 2500, 50, particles=2, coupling="two_way"))
        points = [(0, 0, 0), (1, 0, 0), (1, .5, 0), (0, .5, 0)]
        specs = write_2d(project, mesh, dictionary_header, points, [("triangle", (0, 1, 2)), ("triangle", (0, 2, 3))],
                         {(0, 3): "inlet", (1, 2): "outlet", (0, 1): "lower", (2, 3): "upper"})
        write_json(source / "volume_patches.json", specs)
        for name in ("g", "liggghtsCommands"):
            (self.tutorial / "CFD/constant" / name).write_text("test", encoding="ascii")
        for name in ("voidfraction", "Us", "Ksl", "rho", "vSmoothField", "sSmoothField"):
            (self.tutorial / "CFD/0" / name).write_text("internalField uniform 1;\nboundaryField {}", encoding="ascii")

        prepare_coupled_project(self.case, source, project, self.tutorial, Event())

        cfd = self.case / "CFD"
        self.assertEqual(Project.load(self.case / "input.json"), project)
        self.assertFalse((cfd / "system/blockMeshDict").exists())
        for file in mesh.iterdir():
            self.assertEqual(file.read_bytes(), (cfd / "constant/polyMesh" / file.name).read_bytes())
        self.assertIn("surfaceNormalFixedValue; refValue uniform -0.2", (cfd / "0/U").read_text())
        self.assertIn("internalField uniform 900;", (cfd / "0/rho").read_text())
        self.assertIn("frontAndBack { type empty; }", (cfd / "0/rho").read_text())
        self.assertIn("RASModel kEpsilon;", (cfd / "constant/turbulenceProperties").read_text())
        self.assertIn("fluxRequired", (cfd / "system/fvSchemes").read_text())
        self.assertIn("couplingInterval 50;", (cfd / "constant/couplingProperties").read_text())
        dem = (self.case / "DEM/in.liggghts_run").read_text()
        self.assertIn("couple_every 50 mpi", dem)
        self.assertEqual(dem.count("create_atoms 1 single"), 2)
        self.assertIn("vcm(all,x)", dem)
        self.assertIn("check/timestep/gran 50 0.1 0.1", dem)
        self.assertIn("custom 50 ../DEM/post/particles.lammpstrj", dem)
        self.assertIn("zplane 0.01", dem)
        self.assertEqual((self.case / "DEM/walls.stl").read_text().count("facet normal"), 4)

        dilute = self.root / "dilute"
        prepare_coupled_project(dilute, source, replace(project, dem=replace(project.dem, coupling="one_way")),
                                self.tutorial, Event())
        dilute_config = json.loads((dilute / "cfdem-input.json").read_text())
        self.assertEqual((dilute_config["coupling_mode"], dilute_config["solver"]), ("one_way", "cfdemSolverPiso"))
        coupling = (dilute / "CFD/constant/couplingProperties").read_text()
        self.assertIn("voidFractionModel noVoidFraction;", coupling)
        self.assertIn("KslLimit 0;", coupling)

        manual = self.root / "manual"
        settings = replace(project.dem, positions_m=((.2, .1), (.75, .4)), exit_patches=("outlet",))
        prepare_coupled_project(manual, source, replace(project, dem=settings), self.tutorial, Event())
        dem = (manual / "DEM/in.liggghts_run").read_text()
        self.assertIn("create_atoms 1 single 0.2 0.1 0.005", dem)
        self.assertIn("create_atoms 1 single 0.75 0.4 0.005", dem)
        self.assertEqual((manual / "DEM/walls.stl").read_text().count("facet normal"), 6)
        self.assertIn("inlet { type surfaceNormalFixedValue", (manual / "CFD/0/U").read_text())
        with self.assertRaisesRegex(ValueError, "sobreposta a outra"):
            overlapping = replace(settings, positions_m=((.2, .1), (.2, .1)))
            prepare_coupled_project(self.root / "overlap", source, replace(project, dem=overlapping), self.tutorial, Event())

        cylinder = self.root / "cylinder"
        settings = replace(settings, diameter_um=50_000, positions_m=((.2, .1, .1), (.75, .4)), coupling="auto")
        prepare_coupled_project(cylinder, source, replace(project, dem=settings), self.tutorial, Event())
        cfd = cylinder / "CFD"
        config = json.loads((cylinder / "cfdem-input.json").read_text())
        self.assertEqual((config["particle_geometry"], config["solver"]), ("cylinder2d", "cfdemSolverIB"))
        self.assertEqual(config["initial_positions_m"], [[.2, .1, .005], [.75, .4, .005]])
        self.assertIn('libs ("libfoamlsnCylinder.so");', (cfd / "system/controlDict").read_text())
        self.assertIn("frontAndBack { type empty; }", (cfd / "0/phiIB").read_text())
        coupling = (cfd / "constant/couplingProperties").read_text()
        self.assertIn("voidFractionModel cylinderVoidFraction;", coupling)
        self.assertIn("forceModels (cylinderIBForce);", coupling)
        self.assertIn("IOModel off;", coupling)
        dem = (cylinder / "DEM/in.liggghts_run").read_text()
        self.assertIn("dimension 2\nboundary f f p", dem)
        self.assertIn("fix cfd2 all couple/cfd/force\nfix foamlsnPlane all enforce2d", dem)
        self.assertIn("diameter 0.05 density 25", dem)
        self.assertNotIn("zplane", dem)

    def test_python_particle_script_defines_positions_without_replacing_cfd_settings(self):
        script = self.root / "positions.py"
        script.write_text("def particles(project):\n    return [(project.geometry.length / 4, 0.1), (0.8, 0.1)]\n",
                          encoding="ascii")
        project = Project("Canal", dem=DemSettings(exit_patches=("outlet",)))
        result = run_particle_script(script, project, lambda _: None, Event(), workspace=self.root)
        self.assertEqual(result.dem.positions_m, ((0.25, 0.1), (0.8, 0.1)))
        self.assertEqual(result.dem.particles, 2)
        self.assertEqual(result.dem.exit_patches, ("outlet",))
        self.assertEqual(replace(result, dem=project.dem), project)

    def test_paraview_opens_reconstructed_fluid_and_particle_series(self):
        mesh = self.case / "CFD/constant/polyMesh"
        mesh.mkdir(parents=True)
        (mesh / "points").touch()
        marker, (series,) = paraview_case(self.case, ["0", "0.005"], {"0.005": ((.05, .025, .05),)},
                                          [(0.005, 0, -.04, 0)])
        self.assertTrue(marker.is_file())
        data, = ElementTree.parse(series).findall("./Collection/DataSet")
        self.assertEqual(data.attrib["timestep"], "0.005")
        piece = ElementTree.parse(series.parent / data.attrib["file"]).find("./PolyData/Piece")
        self.assertEqual(piece.find("./Points/DataArray").text, "0.05 0.025 0.05")
        self.assertEqual(piece.find("./PointData/DataArray").text, "0 -0.04 0")

    def test_multi_particle_trajectory_and_vtk_keep_ids_velocities_and_radii(self):
        dump = self.case / "DEM/post/particles.lammpstrj"
        dump.parent.mkdir(parents=True)
        dump.write_text("ITEM: TIMESTEP\n100\nITEM: NUMBER OF ATOMS\n2\nITEM: BOX BOUNDS ff ff ff\n"
                        "0 1\n0 1\n0 1\nITEM: ATOMS id x y z vx vy vz radius\n"
                        "3 0.2 0.2 0.3 0 -1 0 0.001\n1 0.1 0.2 0.3 1 -1 0 0.001\n", encoding="ascii")
        trajectory = particle_trajectory(self.case, ["0", "0.001"], 1e-5)
        points = trajectory["0.001"]
        self.assertEqual([point.identifier for point in points], [1, 3])
        mesh = self.case / "CFD/constant/polyMesh"
        mesh.mkdir(parents=True)
        (mesh / "points").touch()
        _, (series,) = paraview_case(self.case, ["0.001"], {"0.001": tuple(point.position for point in points)},
                                     [], trajectory=trajectory)
        file = ElementTree.parse(series).find("./Collection/DataSet").get("file")
        piece = ElementTree.parse(series.parent / file).find("./PolyData/Piece")
        self.assertEqual(piece.get("NumberOfPoints"), "2")
        self.assertEqual(piece.find("./PointData/DataArray[@Name='ID']").text, "1 3")
        self.assertEqual(piece.find("./PointData/DataArray[@Name='Raio_m']").text, "0.001 0.001")

    def test_dem_step_and_exchange_recommendations_are_independent(self):
        settings = DemSettings(1000, 3000)
        estimate = dem_sizing(settings, cfd_dt=.001, inlet_speed=.1, kinematic_viscosity=.001,
                              fluid_density=1000, min_cell_volume=3.86465845971e-7)
        self.assertAlmostEqual(estimate.cell_ratio, 7.284, places=2)
        self.assertGreater(estimate.volume_ratio, 3)
        self.assertLessEqual(.001 / estimate.substeps, estimate.step_limit)
        self.assertLess(estimate.exchange_limit, estimate.step_limit)

    def test_automatic_coupling_uses_size_and_local_loading(self):
        volume = 1e-9
        small = DemSettings(diameter_um=60)
        self.assertEqual(coupling_regime(small, 1000, volume)[0], "one_way")
        self.assertEqual(coupling_regime(small, 1000, volume, occupancy=12)[0], "two_way")
        self.assertEqual(coupling_regime(replace(small, diameter_um=500), 1000, volume)[0], "two_way")
        self.assertEqual(coupling_regime(replace(small, diameter_um=1500), 1000, volume)[0], "resolved")
        self.assertEqual(coupling_regime(replace(small, diameter_um=1500), 1000, 1e-7, thickness=.05)[0],
                         "resolved")

    def test_passes_profile_and_timeout_to_the_linux_supervisor(self):
        test = self

        class Backend:
            def _shell(self):
                return ["bash"]

            def _path(self, path):
                return f"/mock/{path.name}"

            def run_command(self, command, log, cancel):
                test.assertEqual(command[-9:], ["--command", "/mock/case", "timeout", "--kill-after=5s", "60",
                                                "bash", "/mock/cfdem_smoke.sh", "run", "/opt/cfdem/env.sh"])
                return 0

        self.assertEqual(run_profile(Backend(), "/opt/cfdem/env.sh", "run", self.case, 60, print, Event()), 0)

    def test_project_run_passes_latest_reconstruction_to_driver(self):
        prepare_smoke(self.tutorial, self.case)
        config_file = self.case / "cfdem-input.json"
        config = json.loads(config_file.read_text())
        config.update(reconstruction_mode="latest", reconstruction_frames_requested=10, solver="cfdemSolverIB",
                      particle_geometry="cylinder2d")
        write_json(config_file, config)
        backend, cancel = object(), Event()
        with patch("foamstudio.cfdem.run_profile", return_value=0) as profile, \
             patch("foamstudio.cfdem.summarize_smoke"):
            run_smoke(backend, "/opt/cfdem/env.sh", self.case, None, lambda _: None, cancel, prepared_mesh=True)
        self.assertEqual(profile.call_args.args[:5], (backend, "/opt/cfdem/env.sh", "project", self.case, 0))
        self.assertEqual(profile.call_args.kwargs, {"ranks": 2, "reconstruction": ("latest", 10),
                                                   "solver": "cfdemSolverIB", "particle_geometry": "cylinder2d"})

    def test_sampled_cfdem_reconstruction_uses_selected_times_and_excludes_lagrangian_fields(self):
        self.case.mkdir()
        for time in ("0", "0.001", "0.002", "0.003", "0.004", "0.005"):
            source = self.case / "processor0" / time
            source.mkdir(parents=True)
            for field in ("U", "p"):
                (source / field).touch()

        def reconstruct(command, *, cwd, check):
            self.assertEqual(command, ["reconstructPar", "-noZero", "-noLagrangian", "-time", "0.001,0.003,0.005"])
            self.assertTrue(check)
            for time in command[-1].split(","):
                destination = cwd / time
                destination.mkdir()
                for field in ("U", "p"):
                    (destination / field).touch()

        with patch("foamstudio.cfdem.subprocess.run", side_effect=reconstruct) as process:
            reconstruct_cfdem_sample(self.case, 3)
        process.assert_called_once()
