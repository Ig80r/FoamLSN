import json
import math
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from foamstudio.gravity import dem_gravity,gravity_field
from foamstudio.gravity_ui import AXES,GravityPanel
from foamstudio.project import Box,DemSettings,Flow,Gravity,Project,Resolution
from foamstudio.simulation import prepare_simulation
from foamstudio.cfdem_project import prepare_coupled_project
from foamstudio.cfdem import prepare_smoke


class GravityTests(unittest.TestCase):
    def test_all_signed_axes_and_disable(self):
        for axis in AXES:
            with self.subTest(axis=axis):
                gravity = Gravity(axis=axis,acceleration=2.5)
                expected = tuple((-2.5 if axis[0]=='-' else 2.5) if name==axis[1] else 0 for name in 'XYZ')
                self.assertEqual(gravity.vector,expected)
                self.assertEqual(replace(gravity,enabled=False).vector,(0,0,0))

    def test_invalid_acceleration_and_out_of_plane_gravity_are_rejected(self):
        for value in (0,-1,math.nan,math.inf):
            with self.assertRaises(ValueError):
                Gravity(acceleration=value)
        with self.assertRaisesRegex(ValueError,'2D'):
            Project('Invalid plane',gravity=Gravity(axis='+Z'))
        Project('3D',Box(planar=False),gravity=Gravity(axis='+Z'))
        Project('Disabled Z',gravity=Gravity(enabled=False,axis='+Z'))

    def test_saved_project_and_legacy_defaults_keep_physics_and_mesh_compatibility(self):
        with TemporaryDirectory(dir='.') as directory:
            path = Path(directory)/'project.json'
            old = Project('Legacy')
            old.save(path)
            data = json.loads(path.read_text());data.pop('gravity')
            path.write_text(json.dumps(data))
            self.assertFalse(Project.load(path).gravity_settings.enabled)
            self.assertEqual(Project.load(path),old)
            data['dem'] = {'diameter_um':100}
            path.write_text(json.dumps(data))
            self.assertEqual(Project.load(path).gravity_settings.vector,(0,-9.81,0))
            custom = replace(old,gravity=Gravity(axis='+X',acceleration=1.62))
            custom.save(path)
            self.assertEqual(custom,Project.load(path))
            self.assertTrue(custom.same_mesh(old))

    def test_disable_removes_dem_weight_and_zeros_the_buoyancy_field(self):
        source = 'timestep .001\nfix gravi all gravity 9.81 vector 0 -1 0\nrun 0\n'
        off = Gravity(enabled=False)
        self.assertNotIn('all gravity',dem_gravity(source,off))
        self.assertIn('value (0 0 0);',gravity_field(off))
        self.assertIn('gravity 1.62 vector 0 0 1',dem_gravity(source,Gravity(axis='+Z',acceleration=1.62)))


class GravityCaseTests(unittest.TestCase):
    def setUp(self):
        import test_dem_periodic
        fixture = test_dem_periodic.PeriodicDemTests('test_sphere_inherits_cfd_period_and_cyclic_auxiliary_fields')
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.root,self.source,self.tutorial,self.project = fixture.root,fixture.source,fixture.tutorial,fixture.project

    def test_cfd_gravity_adds_a_real_source_and_pressure_boundary_conditions(self):
        project = replace(self.project,dem=None,gravity=Gravity(axis='+X',acceleration=1.62))
        case = self.root/'cfd-gravity'
        prepare_simulation(case,self.source,project)
        self.assertIn('U ((1.62 0 0) 0);',(case/'constant/fvOptions').read_text())
        self.assertIn('inlet { type fixedFluxPressure; }',(case/'0/p').read_text())
        self.assertIn('value (1.62 0 0);',(case/'constant/g').read_text())
        off = self.root/'cfd-off'
        prepare_simulation(off,self.source,replace(project,gravity=Gravity(enabled=False)))
        self.assertFalse((off/'constant/fvOptions').exists())

    def test_coupled_case_uses_one_vector_for_weight_and_buoyancy(self):
        for name,gravity in (('enabled',Gravity(axis='+X',acceleration=1.62)),('disabled',Gravity(enabled=False))):
            case = self.root/name
            project = replace(self.project,gravity=gravity)
            prepare_coupled_project(case,self.source,project,self.tutorial,Event())
            dem = (case/'DEM/in.liggghts_run').read_text()
            if gravity.enabled:
                self.assertIn('gravity 1.62 vector 1 0 0',dem)
            else:
                self.assertNotIn('all gravity',dem)
            self.assertEqual((case/'CFD/constant/g').read_text(),gravity_field(gravity))
            self.assertFalse((case/'CFD/constant/fvOptions').exists())
            info = json.loads((case/'cfdem-input.json').read_text())
            self.assertEqual(info['gravity_m_s2'],list(gravity.vector))

    def test_tutorial_gravity_is_configurable_too(self):
        case = self.root/'tutorial-off'
        prepare_smoke(self.tutorial,case,gravity=Gravity(enabled=False))
        self.assertNotIn('all gravity',(case/'DEM/in.liggghts_run').read_text())
        self.assertIn('value (0 0 0);',(case/'CFD/constant/g').read_text())


class GravityWidgetTests(unittest.TestCase):
    def test_toggle_direction_and_dimension_update_the_applied_vector(self):
        try:
            root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(root.destroy)
        changes = []
        panel = GravityPanel(root,lambda:changes.append('changed'))
        panel.pack(fill='both',expand=True)
        panel.set_context(planar=False,coupled=True,editable=True)
        panel.load(Gravity())
        panel.axis.set('+Z');panel.acceleration.set('1,62')
        self.assertEqual(panel.read().vector,(0,0,1.62))
        panel.enabled.set(False)
        self.assertEqual(panel.read().vector,(0,0,0))
        self.assertTrue(panel.entry.instate(['disabled']))
        panel.set_context(planar=True,coupled=False,editable=True)
        self.assertNotIn('+Z',panel.selector.cget('values'))
        self.assertTrue(changes)


if __name__=='__main__':
    unittest.main()
