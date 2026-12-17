"""Catalog availability, native field contracts and model-selection behavior."""
import json
import tkinter as tk
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from foamstudio.backend import OpenFoam
from foamstudio.flow_models import FLOW_CATALOG,FLOW_MODELS,availability
from foamstudio.flow_model_ui import FlowModelPicker
from foamstudio.mesh import POLYMESH_FILES
from foamstudio.project import Box,Flow,Project,Resolution
from foamstudio.simulation import prepare_simulation
from foamstudio.solution_results import SolverHistory
from foamstudio.turbulence import ras_fields,turbulence_properties
from foamstudio.ui import Studio


class FlowCatalogTests(unittest.TestCase):
    def test_complete_incompressible_catalog_and_typical_cost_order(self):
        open_cfd=[m for m in FLOW_CATALOG.values() if not availability(m)]
        self.assertEqual(len(open_cfd),34)
        self.assertEqual(len({m.name for m in open_cfd}),34)
        self.assertEqual(sum(m.simulation_type=='RAS' for m in open_cfd),20)
        self.assertEqual(sum(m.simulation_type=='LES' for m in open_cfd),13)
        self.assertEqual([m.cost for m in open_cfd],sorted(m.cost for m in open_cfd))
        self.assertEqual(open_cfd[0].key,'laminar')
        self.assertEqual({m.name for m in open_cfd if m.family=='LES'},
                         {'Smagorinsky','WALE','sigma','kEqn','dynamicKEqn','dynamicLagrangian','DeardorffDiffStress'})

    def test_engine_and_dimension_requirements_are_explicit(self):
        for key in ('wale','sa_des','sa_iddes','sst_sas'):
            with self.assertRaisesRegex(ValueError,'3D'):
                Project('Invalid',flow=Flow(regime=key+'_transient'))
        for key in ('geko','ebrsm','phitf','sigma','sst_ddes','sst_iddes'):
            self.assertIn('Foundation 6',availability(FLOW_CATALOG[key],coupled=True))
        self.assertFalse(availability(FLOW_CATALOG['v2f'],coupled=True))
        self.assertTrue(availability(FLOW_CATALOG['v2f']))
        self.assertTrue(availability(FLOW_CATALOG['geko'],version='2512'))
        self.assertFalse(availability(FLOW_CATALOG['sst'],version='2512'))

    def test_saved_les_model_and_old_regimes_round_trip(self):
        with TemporaryDirectory(dir='.') as folder:
            file=Path(folder)/'project.json'
            for regime in ('steady','transient','ke','sst_transient','wale_transient','sst_iddes_transient'):
                project=Project('Saved',Box(planar=False),flow=Flow(regime=regime))
                project.save(file)
                self.assertEqual(Project.load(file),project)
                self.assertEqual(project.flow.turbulent,regime not in ('steady','transient'))
                self.assertEqual(project.flow.solver,'pimpleFoam' if project.flow.transient else 'simpleFoam')

    def test_model_specific_initial_fields_and_tensors(self):
        patches=(('inlet','inlet'),('outlet','outlet'),('wall','wall'),('periodic','cyclic'),('front','empty'))
        for key in FLOW_CATALOG:
            if key=='laminar':continue
            flow=Flow(regime=key+'_transient')
            fields=ras_fields(flow,patches)
            self.assertEqual(set(fields),{'0/'+name for name in (*flow.model.initial_fields,'nut')},key)
            for name,text in fields.items():
                self.assertIn('periodic { type cyclic; }',text)
                self.assertIn('front { type empty; }',text)
                self.assertNotIn('epsilonLowReWallFunction',text)
            if key in ('lrr','ssg','ebrsm','deardorff'):
                self.assertIn('volSymmTensorField',fields['0/R'])
            if flow.model.low_re:
                self.assertIn('type fixedValue; value uniform 0;',fields['0/nut'])
        self.assertEqual(set(ras_fields(Flow(regime='q_zeta'),patches)),{'0/k','0/epsilon','0/nut'})

    def test_les_filters_and_model_transport_are_configured(self):
        self.assertIn('delta IDDESDelta;',turbulence_properties(Flow(regime='sa_iddes_transient')))
        self.assertIn('kOmegaSSTSASCoeffs { delta cubeRootVol; }',turbulence_properties(Flow(regime='sst_sas_transient')))
        for key in ('dynamic_keqn','dynamic_lagrangian'):
            self.assertIn('filter simple;',turbulence_properties(Flow(regime=key+'_transient')))
        with TemporaryDirectory(dir='.') as folder:
            root=Path(folder);source=root/'mesh/constant/polyMesh';source.mkdir(parents=True)
            for name in POLYMESH_FILES:(source/name).touch()
            for key in ('sa','q_zeta','sst_lm','phitf','lrr','dynamic_lagrangian','wale','deardorff'):
                flow=Flow(regime=key+'_transient')
                case=root/key;prepare_simulation(case,root/'mesh',Project(key,Box(planar=False),flow=flow))
                schemes=(case/'system/fvSchemes').read_text();solution=(case/'system/fvSolution').read_text()
                for name in flow.model.fields:
                    self.assertIn(f'div(phi,{name})',schemes)
                    self.assertIn(name,solution)
                if flow.model.three_dimensional:
                    self.assertIn('div(phi,U) Gauss linear;',schemes)
                    self.assertIn('default backward;',schemes)
                else:self.assertIn('div(phi,U) Gauss upwind;',schemes)

    def test_extra_scalar_and_reynolds_stress_residuals_are_recorded(self):
        history=SolverHistory();history.add('Time = 0.1')
        for name in ('nuTilda','Rxx','ReThetat','flm'):
            history.add(f'smoothSolver: Solving for {name}, Initial residual = 0.01, Final residual = 0.0001, No Iterations 2')
            self.assertEqual(history.rows[.1][name],.01)
            self.assertEqual(history.final[.1][name],.0001)


class FlowModelWidgetTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        self.root.geometry('1000x735+5000+5000')
        def close():
            for job in self.root.tk.call('after','info'):self.root.after_cancel(job)
            self.root.destroy()
        self.addCleanup(close)

    def test_picker_only_shows_compatible_models_and_has_per_model_help(self):
        chosen=[]
        picker=FlowModelPicker(self.root,'laminar',chosen.append,planar=True,version='2606',coupled=False)
        self.assertEqual(len(picker.table.get_children()),20)
        self.assertFalse(picker.table.exists('wale'))
        picker.table.selection_set('ke');picker.describe()
        self.assertEqual(picker.table.item('ke','values')[-1],'(?)')
        help_window=picker.help_selected();self.assertIn('kEpsilon',help_window.title());help_window.destroy()
        picker.search.set('WALE');self.assertFalse(picker.table.get_children())
        self.root.update()
        self.assertGreater(picker.apply_button.winfo_height(),1)
        picker.destroy()
        picker=FlowModelPicker(self.root,'wale',chosen.append,planar=False,version='2606',coupled=False)
        picker.search.set('LES');self.assertEqual(len(picker.table.get_children()),7)
        picker.destroy()

    def test_selecting_and_loading_les_preserves_transient_mode(self):
        with TemporaryDirectory(dir='.') as folder:
            root=Path(folder).resolve();path=root/'project.json'
            project=Project('3D',Box(planar=False),Resolution(4,4,4));project.save(path)
            app=Studio(self.root,OpenFoam(),root/'ui');app._load(path)
            app._choose_flow_model('wale');app._set_project_controls()
            self.assertEqual(app.form['time_mode'][0].get(),'Transiente')
            self.assertTrue(app.form['time_mode'][1].instate(['disabled']))
            self.assertEqual(app._input().flow.les_model,'WALE')
            app._input().save(path);app._load(path)
            self.assertEqual(app.form['flow_model'][0].get(),FLOW_MODELS['wale'])
            self.assertEqual(app._input().flow.model.key,'wale')
            app._choose_flow_model('ke');app._set_project_controls()
            self.assertFalse(app.form['time_mode'][1].instate(['disabled']))

    def test_reynolds_stress_residuals_fit_a_narrow_plot(self):
        from foamstudio.analysis_views import ResidualPlot
        plot=ResidualPlot(self.root);plot.pack(fill='both',expand=True)
        self.root.geometry('470x400+5000+5000');self.root.update()
        names=('Ux','Uy','Uz','p','Rxx','Rxy','Rxz','Ryy','Ryz','Rzz','epsilon')
        plot.update_data({1:{name:.01 for name in names},2:{name:.001 for name in names}},None)
        plot.redraw()
        for item in plot.find_all():
            if plot.type(item)=='text' and plot.itemcget(item,'text') in names:
                self.assertLess(plot.bbox(item)[2],plot.winfo_width())
