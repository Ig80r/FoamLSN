"""Direct MPI reads preserve the global cell order and never reconstruct fields."""
import tkinter as tk
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from foamstudio.case_fields import CaseFields
from foamstudio.backend import OpenFoam
from foamstudio.flow_models import FLOW_MODELS
from foamstudio.project import Box,Project,Resolution,Flow,DemSettings
from foamstudio.simulation import solve_case
from foamstudio.ui import Studio


def field(path,values,vector=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    text=' '.join('('+ ' '.join(map(str,row))+')' if vector else str(row) for row in values)
    kind='vector' if vector else 'scalar'
    path.write_text(f'internalField nonuniform List<{kind}> {len(values)} ({text});\nboundaryField {{}}\n')


def rank_data(case):
    for index,labels in enumerate(((2,0),(3,1))):
        rank=case/f'processor{index}';mesh=rank/'constant/polyMesh';mesh.mkdir(parents=True)
        (mesh/'cellProcAddressing').write_text(f'{len(labels)}\n(\n'+ '\n'.join(map(str,labels))+'\n)\n')
        for time in ('0.1','0.2'):
            field(rank/time/'p',[10+i for i in labels])
            field(rank/time/'U',[(i,100+i,0) for i in labels],True)
    return case


class DirectFieldsTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory(dir='.');self.addCleanup(temp.cleanup)
        self.case=rank_data(Path(temp.name))

    def test_maps_shuffled_scalar_and_vector_cells_and_caches_only_addressing(self):
        fields=CaseFields(self.case)
        self.assertTrue(fields.decomposed);self.assertEqual(fields.times,['0.1','0.2'])
        self.assertEqual(fields.read('0.1','p','scalar',4),[10,11,12,13])
        address=fields.address
        self.assertEqual(fields.read('0.2','U','vector',4,vectors=True),[(i,100+i,0) for i in range(4)])
        self.assertIs(fields.address,address)
        self.assertFalse((self.case/'0.1').exists())

    def test_only_complete_instants_and_fields_are_exposed(self):
        (self.case/'processor1/0.2/U').unlink()
        fields=CaseFields(self.case)
        self.assertEqual(fields.times,['0.1'])
        self.assertFalse(fields.has_field('0.2','U'))
        with self.assertRaisesRegex(ValueError,'completo'):fields.read('0.2','p','scalar',4)

    def test_invalid_or_incomplete_addressing_is_rejected(self):
        path=self.case/'processor1/constant/polyMesh/cellProcAddressing'
        for text,message in (('2 (3 0)','repetidas'),('1 (3)','cobrem')):
            path.write_text(text)
            with self.assertRaisesRegex(ValueError,message):CaseFields(self.case).read('0.1','p','scalar',4)

    def test_uniform_local_fields_and_optional_fields(self):
        for index in range(2):
            (self.case/f'processor{index}/0.1/nut').write_text('internalField uniform 0;')
        fields=CaseFields(self.case)
        self.assertTrue(fields.has_field('0.1','nut'))
        self.assertEqual(fields.read('0.1','nut','scalar',4),[0,0,0,0])

    def test_serial_fields_remain_preferred_when_the_case_was_reconstructed(self):
        field(self.case/'0.2/p',[1,2,3,4]);field(self.case/'0.2/U',[(1,0,0)]*4,True)
        fields=CaseFields(self.case)
        self.assertFalse(fields.decomposed)
        self.assertEqual(fields.read('0.2','p','scalar',4),[1,2,3,4])

    def test_physical_fluxes_are_added_without_processor_interfaces(self):
        for index in range(2):
            root=self.case/f'processor{index}'
            (root/'constant/polyMesh/boundary').write_text('3 (\ninlet { type patch; nFaces 1; }\noutlet { type patch; nFaces 1; }\nprocBoundary { type processor; nFaces 99; }\n)')
            (root/'0.1/phi').write_text('boundaryField {\ninlet { value uniform -1; }\noutlet { value uniform 1; }\nprocBoundary { value uniform 999; }\n}')
        self.assertEqual(CaseFields(self.case).fluxes('0.1',('inlet','outlet')),{'inlet':-2.,'outlet':2.})

    def test_mpi_solver_skips_reconstruction_for_all_frames(self):
        destination=self.case/'run';destination.mkdir()
        class Backend:
            def __init__(self):self.commands=[]
            def run(self,args,case,emit,cancel):
                self.commands.append(args)
                if args[0]=='mpirun':rank_data(case)
                return 0
        backend=Backend()
        times=solve_case(destination,Flow(regime='transient',iterations=2,delta_t=.1,cores=2,reconstruction='decomposed'),
                         backend,lambda _:None,Event())
        self.assertEqual(times,['0.1','0.2'])
        self.assertEqual([command[0] for command in backend.commands],['decomposePar','mpirun'])
        self.assertIn('uncollated',backend.commands[0])


class ModeAndPhysicsTests(unittest.TestCase):
    def setUp(self):
        try:self.root=tk.Tk()
        except tk.TclError as error:self.skipTest(str(error))
        def close():
            for job in self.root.tk.call('after','info'):self.root.after_cancel(job)
            self.root.destroy()
        self.addCleanup(close)
        temp=TemporaryDirectory(dir='.');self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name).resolve();self.file=self.folder/'project.json'
        Project('Shared project',dem=DemSettings()).save(self.file)
        self.app=Studio(self.root,OpenFoam(),self.folder/'ui')

    def test_cfd_selection_hides_dem_immediately_and_survives_loading(self):
        app=self.app;app._switch_mode('cfdem');app._load(self.file)
        app.physics_tabs.select(app.insertion_panel)
        app._switch_mode('home');app._switch_mode('cfd')
        self.assertNotIn(str(app.insertion_panel),app.physics_tabs.tabs())
        self.assertFalse(app.dem_button.winfo_manager())
        self.assertFalse(app.dem_layout_button.winfo_manager())
        self.assertNotEqual(app.physics_tabs.select(),str(app.insertion_panel))
        app._load(self.file)
        self.assertEqual(app.mode,'cfd')
        self.assertNotIn(str(app.insertion_panel),app.physics_tabs.tabs())
        self.assertNotIn('partículas',app.physics_tabs.descriptions[str(app.fluid_page)])

    def test_boundary_view_selectors_are_hidden_only_in_2d_and_models_are_filtered(self):
        app=self.app;app._switch_mode('cfd');app._load(self.file);app._set_project_controls()
        self.assertFalse(app.physics_display_modes.winfo_manager())
        self.assertFalse(app.boundary_patch_picker.winfo_manager())
        self.assertNotIn(FLOW_MODELS['wale'],app.form['flow_model'][1].cget('values'))
        self.assertFalse(app.adaptation_controls.winfo_manager())
        app.form['mode'][0].set('3D');app._set_project_controls()
        self.assertTrue(app.physics_display_modes.winfo_manager())
        self.assertTrue(app.boundary_patch_picker.winfo_manager())
        self.assertIn(FLOW_MODELS['wale'],app.form['flow_model'][1].cget('values'))
