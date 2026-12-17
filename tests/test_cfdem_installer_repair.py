"""Regression checks for the actual failed non-VTK installer build."""
from pathlib import Path
from tempfile import TemporaryDirectory
import importlib.util
import os
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from foamstudio.windows_setup import Options, provision_cfdem


class InstallerRepairTests(unittest.TestCase):
    def test_missing_vtk_guard_is_applied_to_source_and_style_registration_once(self):
        script=Path('packaging/install_cfdem.sh').read_text(encoding='utf-8')
        block=script.split("python3 - <<'PY'\n",1)[1].split('\nPY\n',1)[0]
        with TemporaryDirectory() as folder:
            previous=Path.cwd()
            try:
                os.chdir(folder)
                for name in ('dump_mesh_vtk.cpp','dump_mesh_vtk.h'):
                    Path(name).write_text('#include <vtkDataSet.h>\nDumpStyle(mesh/vtk,DumpMeshVTK)\n')
                exec(compile(block,'installer_vtk_patch','exec'),{})
                first=Path('dump_mesh_vtk.cpp').read_text()
                exec(compile(block,'installer_vtk_patch','exec'),{})
                self.assertEqual(Path('dump_mesh_vtk.cpp').read_text(),first)
                for name in ('dump_mesh_vtk.cpp','dump_mesh_vtk.h'):
                    text=Path(name).read_text()
                    self.assertTrue(text.startswith('#ifdef LAMMPS_VTK'))
                    self.assertTrue(text.endswith('#endif // LAMMPS_VTK\n'))
                    self.assertEqual(text.count('FOAMLSN_OPTIONAL_VTK'),1)
            finally:os.chdir(previous)

    def options(self):
        return Options(Path('F:/FoamLSN'), 'wsl.exe', 'Ubuntu-24.04','2606','auto',True,False)

    def test_failure_dialog_contains_the_compiler_error_from_the_linux_log(self):
        with patch('foamstudio.windows_setup.command',side_effect=[(1,''),(0,'fatal error: vtkDataSet.h: No such file or directory')]) as command, \
             patch('foamstudio.windows_setup.interactive',return_value=2):
            with self.assertRaisesRegex(OSError,'vtkDataSet.h'):
                provision_cfdem(Path('F:/payload'),self.options(),'Ubuntu-24.04',lambda _:None)
            self.assertIn('install.log',command.call_args.args[0][-1])

    def test_valid_existing_profile_does_not_restart_installation(self):
        with patch('foamstudio.windows_setup.command',return_value=(0,'/home/igor/profile.sh')), \
             patch('foamstudio.windows_setup.interactive') as interactive:
            profile=provision_cfdem(Path('F:/payload'),self.options(),'Ubuntu-24.04',lambda _:None)
        self.assertEqual(profile,'/home/igor/profile.sh');interactive.assert_not_called()

    def test_repacking_a_setup_payload_replaces_scripts_without_duplicate_entries(self):
        spec=importlib.util.spec_from_file_location('foamlsn_build_setup',Path('packaging/build_setup.py'))
        builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        checked=[]
        with TemporaryDirectory() as folder:
            folder=Path(folder);portable=folder/'portable';portable.mkdir()
            for name in ('install_openfoam.sh','install_cfdem.sh','cfdem-profile.sh','uninstall.ps1'):
                (portable/name).write_text('obsolete bundled script')
            def compile(command,**kwargs):
                if command[0]=='windres':
                    with ZipFile(Path(kwargs['cwd'])/'payload.zip') as archive:
                        names=archive.namelist()
                        self.assertEqual(len(names),len(set(names)))
                        self.assertIn(b'FOAMLSN_OPTIONAL_VTK',archive.read('install_cfdem.sh'))
                        self.assertNotIn(b'obsolete bundled script',archive.read('cfdem-profile.sh'))
                    checked.append(True)
            with patch.object(builder.subprocess,'run',side_effect=compile):
                builder.build(portable,folder/'setup.exe')
        self.assertEqual(checked,[True])


if __name__=='__main__':unittest.main()
