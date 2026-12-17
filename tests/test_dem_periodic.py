import json
from dataclasses import replace
from pathlib import Path
from threading import Event
import unittest

import test_cfdem
from foamstudio.cfdem_periodic import image_distance,patch_native_sources,periodic_axes
from foamstudio.cfdem_project import prepare_coupled_project
from foamstudio.gmsh_import import write_2d
from foamstudio.mesh import dictionary_header
from foamstudio.project import Project,Box,Resolution,Flow,DemSettings,write_json
from foamstudio.volume_view import VolumeMesh
from foamstudio.cfdem import particle_trajectory,particle_positions


class PeriodicDemTests(unittest.TestCase):
    def setUp(self):
        fixture=test_cfdem.CfdemSmokeTests('test_prepares_only_inputs_and_limits_the_run_to_five_exchanges')
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.root,self.tutorial=fixture.root,fixture.tutorial
        for name in ('g','liggghtsCommands'):(self.tutorial/'CFD/constant'/name).write_text('test')
        for name in ('voidfraction','Us','Ksl','rho','vSmoothField','sSmoothField'):
            (self.tutorial/'CFD/0'/name).write_text('internalField uniform 1;\nboundaryField {}')
        self.project=Project('Periodic box',Box(1,.5,.01),Resolution(method='external'),
            Flow(regime='transient',cores=2,iterations=2,delta_t=.001,max_courant=0),
            external={'dimension':2,'name':'box.msh','data':'test','scale':1,
                      'roles':{'lower':'cyclic','upper':'cyclic'}},
            patch_pairs=(('lower','upper',(0,.5,0)),),
            dem=DemSettings(5_000,3000,100,positions_m=((.2,.001),),coupling='two_way'))
        self.source=self.root/'mesh'
        points=[(0,0,0),(1,0,0),(1,.5,0),(0,.5,0)]
        specs=write_2d(self.project,self.source/'constant/polyMesh',dictionary_header,points,
                       [('triangle',(0,1,2)),('triangle',(0,2,3))],
                       {(0,3):'inlet',(1,2):'outlet',(0,1):'lower',(2,3):'upper'})
        write_json(self.source/'volume_patches.json',specs)

    def prepare(self,name,settings=None):
        case=self.root/name
        prepare_coupled_project(case,self.source,replace(self.project,dem=settings or self.project.dem),self.tutorial,Event())
        return case

    def test_sphere_inherits_cfd_period_and_cyclic_auxiliary_fields(self):
        case=self.prepare('sphere')
        dem=(case/'DEM/in.liggghts_run').read_text()
        self.assertIn('boundary f p f',dem)
        self.assertNotIn('yplane',dem)
        data=json.loads((case/'cfdem-input.json').read_text())
        self.assertEqual(data['periodic_axes'],[False,True,False])
        self.assertEqual(data['periodic_lengths_m'],[0,.5,0])
        self.assertAlmostEqual(data['initial_positions_m'][0][1],.001)
        for name in ('voidfraction','Us','Ksl','rho','vSmoothField','sSmoothField'):
            text=(case/'CFD/0'/name).read_text()
            self.assertIn('lower { type cyclic; }',text);self.assertIn('upper { type cyclic; }',text)

    def test_cylinder_keeps_its_artificial_z_period_separate_from_cfd_periodicity(self):
        case=self.prepare('cylinder',replace(self.project.dem,coupling='resolved'))
        dem=(case/'DEM/in.liggghts_run').read_text()
        self.assertIn('dimension 2\nboundary f p p',dem)
        self.assertNotIn('zplane',dem)
        coupling=(case/'CFD/constant/couplingProperties').read_text()
        self.assertIn('periodicLengths (0 0.5 0);',coupling)
        self.assertIn('wall_blockPeriodicityCheck { x true; y false; z true; }',coupling)
        solution=(case/'CFD/system/fvSolution').read_text()
        self.assertLess(solution.index('pFinal'),solution.index('phiIB'))

    def test_cylinder_stl_walls_have_room_for_periodic_topology_ghosts(self):
        case = self.prepare('cylinder-stl', replace(self.project.dem, coupling='resolved', exit_patches=()))
        dem = (case/'DEM/in.liggghts_run').read_text()
        self.assertTrue((case/'DEM/walls.stl').is_file())
        bounds = next(line.split()[3:9] for line in dem.splitlines() if line.startswith('region reg block'))
        self.assertGreaterEqual(float(bounds[5])-float(bounds[4]), 2.)

    def test_overlap_across_the_periodic_seam_is_rejected(self):
        settings=replace(self.project.dem,positions_m=((.2,.001),(.2,.499)))
        with self.assertRaisesRegex(ValueError,'sobreposta a outra'):
            self.prepare('overlap',settings)

    def test_outside_periodic_coordinate_is_wrapped_into_the_original_box(self):
        case=self.prepare('wrapped',replace(self.project.dem,positions_m=((.2,-.001),)))
        data=json.loads((case/'cfdem-input.json').read_text())
        self.assertAlmostEqual(data['initial_positions_m'][0][1],.499)

    def test_missing_opposite_face_is_rejected(self):
        mesh=VolumeMesh(self.source/'constant/polyMesh')
        with self.assertRaisesRegex(ValueError,'duas faces completas'):
            periodic_axes(mesh,{'lower':'cyclic'})

    def test_minimum_image_distance_wraps_only_enabled_directions(self):
        self.assertAlmostEqual(image_distance((.5,.001,.005),(.5,.499,.005),(0,0,0),(1,.5,.01),(False,True,False)),.002)
        self.assertAlmostEqual(image_distance((.001,.25,.005),(.999,.25,.005),(0,0,0),(1,.5,.01),(False,True,False)),.998)

    def test_native_patch_is_validated_and_idempotent(self):
        source=self.root/'native';base=source/'lagrangian/cfdemParticle'
        cloud=base/'cfdemCloud/cfdemCloud.C';cloud.parent.mkdir(parents=True)
        cloud.write_text('#include "versionInfo.H"\n')
        weighted=base/'subModels/voidFractionModel/dividedVoidFraction/setWeightedSource.H'
        weighted.parent.mkdir(parents=True);weighted.write_text('for(int iDir=0;iDir<3;iDir++) {\n}\n')
        patch_native_sources(source);first=(cloud.read_bytes(),weighted.read_bytes())
        patch_native_sources(source)
        self.assertEqual(first,(cloud.read_bytes(),weighted.read_bytes()))
        self.assertIn('wall_periodicityCheckRange(iDir) == 0',weighted.read_text())

    def test_cylinder_build_options_do_not_pass_diff_markers_to_the_linker(self):
        options=Path('foamstudio/assets/cfdem-cylinder/Make/options').read_text()
        self.assertNotIn('+',options.split())

    def test_dump_coordinates_are_wrapped_without_changing_ids_or_velocity(self):
        case=self.prepare('dump-images')
        dump=case/'DEM/post/particles.lammpstrj';dump.parent.mkdir()
        dump.write_text('ITEM: TIMESTEP\n100\nITEM: NUMBER OF ATOMS\n1\n'
                        'ITEM: BOX BOUNDS ff pp ff\n0 1\n0 .5\n0 .01\n'
                        'ITEM: ATOMS id x y z vx vy vz radius\n7 .2 .501 .005 0 1 0 .0025\n')
        point=particle_trajectory(case,['0.001'],.00001)['0.001'][0]
        self.assertAlmostEqual(point.position[1],.001)
        self.assertEqual((point.identifier,point.velocity),(7,(0.,1.,0.)))

    def test_native_cfd_particle_output_uses_the_same_periodic_image(self):
        case=self.prepare('cfd-images')
        path=case/'CFD/processor0/0.001/lagrangian/particleCloud/positions'
        path.parent.mkdir(parents=True);path.write_text('1\n(\n(.2 .501 .005) 0\n)\n')
        point=particle_positions(case/'CFD',['0.001'])['0.001'][0]
        self.assertAlmostEqual(point[1],.001)


if __name__=='__main__':unittest.main()
