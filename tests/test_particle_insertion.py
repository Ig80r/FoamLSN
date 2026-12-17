import json
import math
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace

from foamstudio.geometry_script import run_particle_script
from foamstudio.particle_insertion import insertion_plan, write_insertion_schedule
from foamstudio.project import Box, DemSettings, Flow, Project


class InsertionTests(unittest.TestCase):
    def test_fractional_rate_uses_absolute_time_without_rounding_drift(self):
        settings = DemSettings(particles=8, insertion_pattern="line", insertion_mode="per_second", insertion_rate=3)
        events = insertion_plan(settings, (0,0,0), (1,1,1), True, .01)
        self.assertEqual([e[0] for e in events], [0,34,67,100,134,167,200,234])

    def test_line_batches_repeat_at_the_source_with_exact_step_interval(self):
        settings = DemSettings(particles=8, insertion_pattern="line", insertion_mode="per_steps",
                               insertion_batch=3, insertion_every=17, insertion_extent_m=(.4,0,0))
        events = insertion_plan(settings, (0,0,0), (1,1,1), True, .001)
        self.assertEqual([e[0] for e in events], [0,0,0,17,17,17,34,34])
        self.assertEqual(events[0][1], events[3][1])
        self.assertAlmostEqual(events[2][1][0]-events[0][1][0], .4)

    def test_cloud_is_reproducible_and_has_no_initial_overlaps(self):
        settings = DemSettings(particles=100, insertion_pattern="cloud", diameter_um=1000,
                               insertion_extent_m=(.03,.03,.01))
        args = (settings, (0,0,0), (1,1,1), True, .001)
        events = insertion_plan(*args)
        self.assertEqual(events, insertion_plan(*args))
        self.assertTrue(all(math.dist(a[1],b[1]) >= .001 for i,a in enumerate(events) for b in events[i+1:]))

    def test_python_schedule_roundtrips_and_keeps_cfd_configuration(self):
        with TemporaryDirectory(dir=".") as folder:
            root = Path(folder).resolve()
            script = root / "insert.py"
            script.write_text('def insertion(project):\n    return [{"step": 0, "position": (.2,.3)},'
                              '{"time_s": .0025, "position": (.4,.3), "velocity": (1,0,0)}]\n')
            project = Project("Schedule", dem=DemSettings(substeps=10), flow=Flow(delta_t=.01))
            result = run_particle_script(script, project, lambda _: None, Event(), workspace=root)
            self.assertEqual([e[0] for e in result.dem.insertion_events], [0,3])
            self.assertEqual(result.dem.insertion_events[1][2], (1,0,0))
            self.assertEqual(replace(result, dem=project.dem), project)
            result.save(root/"project.json")
            self.assertEqual(result, Project.load(root/"project.json"))

    def test_schedule_splits_runs_within_an_exchange_and_checks_periodic_images(self):
        with TemporaryDirectory(dir=".") as folder:
            root = Path(folder)
            commands = write_insertion_schedule(root, [(3,(.5,.001,.5),(1,0,0)), (10,(.5,.2,.5),(0,0,0))],
                                                10, 2, .01, 3000, (0,0,0),(1,1,1),(False,True,False))
            first = (root/"schedule/0.in").read_text()
            second = (root/"schedule/10.in").read_text()
            self.assertTrue(first.startswith("run 3\n"))
            self.assertTrue(first.endswith("run 7\n"))
            self.assertIn("region foamlsnCheck union 2", first)
            self.assertIn("FOAMLSN_INSERTION_SKIPPED", first)
            self.assertTrue(second.startswith("region"))
            self.assertIn("foamlsnInsertion", commands)


class InsertionMouseTests(unittest.TestCase):
    def test_drag_source_moves_the_preview_and_applied_configuration(self):
        from foamstudio.particle_editor import ParticleEditor
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        root.geometry("1100x800")
        dem = DemSettings(particles=3, insertion_pattern="line", insertion_extent_m=(.2,0,0))
        studio = SimpleNamespace(worker=None, dem_settings=dem, _save_insertion_template=lambda: None,
                                 _schedule_preview=lambda: None)
        editor = ParticleEditor(root, studio)
        editor.pack(fill="both", expand=True)
        editor.set_project(Project("Drag", Box(1,1,.01), dem=dem))
        root.update()
        editor.view.redraw()
        x,y = editor.view.project_point(editor.origin)
        before = editor.events
        editor.view._start(SimpleNamespace(x=x,y=y,state=0))
        editor.view._move(SimpleNamespace(x=x+editor.view.projection[0]*.1,y=y,state=0))
        editor.view._end(SimpleNamespace(x=x,y=y))
        self.assertAlmostEqual(editor.events[0][1][0]-before[0][1][0], .1)
        self.assertTrue(editor.apply())
        self.assertAlmostEqual(studio.dem_settings.insertion_origin_m[0], .6)

    def test_planar_script_preview_has_the_same_z_as_the_backend(self):
        dem = DemSettings(insertion_mode="script", insertion_events=((7,(.2,.3),(0,0,0)),))
        events = insertion_plan(dem, (0,0,-.01), (1,1,.03), True, .001)
        self.assertAlmostEqual(events[0][1][2], .01)


class InsertionPreparationTests(unittest.TestCase):
    def test_timed_cloud_writes_the_preview_plan_and_loads_the_command_library(self):
        import test_dem_periodic
        from foamstudio.cfdem_project import prepare_coupled_project
        fixture = test_dem_periodic.PeriodicDemTests('test_sphere_inherits_cfd_period_and_cyclic_auxiliary_fields')
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        dem = replace(fixture.project.dem, positions_m=(), particles=4,
                      insertion_pattern="cloud", insertion_mode="per_steps", insertion_batch=2,
                      insertion_every=50, insertion_extent_m=(.05,.05,.001))
        project = replace(fixture.project, dem=dem)
        case = fixture.root/'cloud-scheduled'
        prepare_coupled_project(case, fixture.source, project, fixture.tutorial, Event())
        data = json.loads((case/'cfdem-input.json').read_text())
        preview = insertion_plan(dem,(0,0,0),(1,.5,.01),True,.00001)
        self.assertEqual([e[0] for e in data['insertion_events']], [e[0] for e in preview])
        self.assertEqual([e[1] for e in data['insertion_events']], [list(e[1]) for e in preview])
        self.assertEqual(len(data['initial_positions_m']), 2)
        self.assertIn('foamlsnInsertion', (case/'CFD/constant/liggghtsCommands').read_text())
        self.assertIn('libfoamlsnCylinder.so', (case/'CFD/system/controlDict').read_text())


if __name__ == "__main__":
    unittest.main()
