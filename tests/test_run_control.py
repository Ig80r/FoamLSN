import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from threading import Event
import time
import unittest

import test_cfdem
from foamstudio.backend import Cancelled
from foamstudio.cfdem import summarize_smoke
from foamstudio.field_data import field_times
from foamstudio.project import Flow
from foamstudio.run_control import set_control, solver_stop
from foamstudio.simulation import solve_case


class StopTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.case=Path(folder.name)
        (self.case/'system').mkdir()
        (self.case/'system/controlDict').write_text('stopAt endTime;\nrunTimeModifiable false;\nendTime 99;\n')

    def test_stop_writes_checkpoint_request_and_leaves_cancellation_unset(self):
        stop,cancel=Event(),Event()
        messages=[]
        initial_mtime=(self.case/"system/controlDict").stat().st_mtime
        with solver_stop(self.case,stop,messages.append):
            stop.set()
            deadline=time.monotonic()+3
            while 'stopAt writeNow;' not in (self.case/'system/controlDict').read_text():
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.01)
        text=(self.case/'system/controlDict').read_text()
        self.assertIn('runTimeModifiable true;',text)
        self.assertIn('endTime 99;',text)
        self.assertGreater((self.case/"system/controlDict").stat().st_mtime-initial_mtime,10)
        self.assertFalse(cancel.is_set())
        self.assertTrue(messages)
        self.assertFalse(list((self.case/'system').glob('.foamlsn-control-*')))

    def test_parallel_sample_reconstructs_available_frames_including_the_stop(self):
        stop=Event();commands=[]
        class Backend:
            def run(_,args,case,emit,cancel):
                commands.append(args)
                if args[0]=='mpirun':
                    for name in ('0.1','0.2','0.3'):
                        folder=case/'processor0'/name;folder.mkdir(parents=True)
                        for field in ('U','p'):(folder/field).touch()
                    stop.set()
                elif args[0]=='reconstructPar':
                    names=args[args.index('-time')+1].split(',')
                    for name in names:shutil.copytree(case/'processor0'/name,case/name)
                return 0
        flow=Flow(regime='transient',cores=2,iterations=100,delta_t=.1,reconstruction='sample',reconstruction_frames=2)
        times=solve_case(self.case,flow,Backend(),lambda _:None,Event(),stop=stop)
        self.assertEqual(times,['0.1','0.3'])
        self.assertEqual(field_times(self.case),times)
        self.assertEqual(commands[-1],['reconstructPar','-time','0.1,0.3','-noZero'])

    def test_stop_does_not_swallow_cancellation(self):
        class Backend:
            def run(*args):raise Cancelled('cancelled')
        with self.assertRaises(Cancelled):
            solve_case(self.case,Flow(),Backend(),lambda _:None,Event(),stop=Event())


class PartialSummaryTests(unittest.TestCase):
    def test_stopped_summary_uses_actual_time_and_keeps_the_requested_end(self):
        fixture=test_cfdem.CfdemSmokeTests('test_prepares_only_inputs_and_limits_the_run_to_five_exchanges')
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        case=fixture.case
        from foamstudio.cfdem import prepare_smoke
        prepare_smoke(fixture.tutorial,case)
        frame=case/'CFD/0.002';frame.mkdir()
        for name in ('U','p','voidfraction'):(frame/name).touch()
        post=case/'DEM/post';post.mkdir();(post/'velocity.txt').write_text('0.001 0 -1 0\n0.002 0 -2 0\n')
        config=json.loads((case/'cfdem-input.json').read_text())
        result=summarize_smoke(case,config,stopped=True)
        self.assertTrue(result['stopped'])
        self.assertEqual(result['requested_end_time_s'],'0.005')
        self.assertEqual(result['end_time_s'],'0.002')
        self.assertEqual(result['exchanges_completed'],2)
        self.assertEqual(result['particle_velocity_m_s'],[0,-2,0])
        with self.assertRaisesRegex(RuntimeError,'tempo final'):
            summarize_smoke(case,config)


if __name__=='__main__':unittest.main()
