"""Exercise real Bash profile selection without requiring OpenFOAM or MPI."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

DRIVER=Path(__file__).resolve().parents[1]/'foamstudio/cfdem_smoke.sh'


@unittest.skipUnless(sys.platform=='linux','Requires Bash on Linux/WSL')
class ProfileSelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name)
        binaries=self.home/'bin';binaries.mkdir()
        for command in ('blockMesh','checkMesh','decomposePar','reconstructPar','cfdemSolverPiso','mpirun'):
            path=binaries/command;path.write_text('#!/bin/sh\nexit 0\n');path.chmod(0o755)
        self.env={**os.environ,'HOME':str(self.home),'PATH':str(binaries)+':'+os.environ['PATH']}
        self.managed=self.home/'.local/share/foamlsn/cfdem-6/foamlsn-cfdem6.sh'
        self.legacy=self.home/'OpenFOAM-CFDEM/foamlsn-cfdem6.sh'

    def profile(self,path,version='6'):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(f'export WM_PROJECT_VERSION={version}\n')

    def run_driver(self,profile=''):
        return subprocess.run(['bash',str(DRIVER),'probe',profile],env=self.env,
                              capture_output=True,text=True,timeout=15)

    def test_empty_setting_prefers_the_managed_installer_profile(self):
        self.profile(self.managed);self.profile(self.legacy)
        result=self.run_driver();self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(f'CFDEM_PROFILE={self.managed}',result.stdout)

    def test_manual_legacy_installation_remains_supported(self):
        self.profile(self.legacy)
        result=self.run_driver();self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(f'CFDEM_PROFILE={self.legacy}',result.stdout)

    def test_broken_managed_profile_does_not_mask_a_working_manual_profile(self):
        self.profile(self.managed,version='2606');self.profile(self.legacy)
        result=self.run_driver();self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(f'CFDEM_PROFILE={self.legacy}',result.stdout)

    def test_explicit_valid_profile_takes_precedence(self):
        self.profile(self.managed);self.profile(self.legacy)
        result=self.run_driver(str(self.legacy));self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn(f'CFDEM_PROFILE={self.legacy}',result.stdout)

    def test_explicit_missing_profile_is_reported_without_silent_replacement(self):
        self.profile(self.managed)
        missing=self.home/'custom/missing.sh';result=self.run_driver(str(missing))
        self.assertEqual(result.returncode,2);self.assertIn(str(missing),result.stderr)

    def test_missing_installations_report_both_searched_paths(self):
        result=self.run_driver();self.assertEqual(result.returncode,2)
        self.assertIn(str(self.managed),result.stderr);self.assertIn(str(self.legacy),result.stderr)


if __name__=='__main__':unittest.main()
