"""Build and exercise real Linux packages in isolated user directories."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from foamstudio import __version__


ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform=='linux' and shutil.which('gcc') and shutil.which('dpkg-deb'),'Requires Linux packaging tools')
class LinuxInstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=TemporaryDirectory(prefix='foamlsn-package-tests-')
        cls.root=Path(cls.temp.name)
        spec=importlib.util.spec_from_file_location('foamlsn_build_linux',ROOT/'packaging/build_linux.py')
        builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
        cls.installer,cls.deb,cls.checksums=builder.build(cls.root/'dist',commit='test-commit')

    @classmethod
    def tearDownClass(cls):cls.temp.cleanup()

    def setUp(self):
        temp=TemporaryDirectory(prefix='foamlsn-user-tests-');self.addCleanup(temp.cleanup)
        self.folder=Path(temp.name);home=self.folder/'home';home.mkdir()
        self.env={**os.environ,'HOME':str(home),'XDG_DATA_HOME':str(home/'data'),'PYTHONDONTWRITEBYTECODE':'1'}
        self.prefix=self.folder/'Program with spaces'
        self.bin=self.folder/'bin';self.desktop=self.folder/'applications'

    def install(self,bundle=None):
        return subprocess.run(['sh',str(bundle or self.installer),'--prefix',str(self.prefix),'--bin-dir',str(self.bin),
                               '--desktop-dir',str(self.desktop)],env=self.env,text=True,capture_output=True,timeout=30)

    def test_debian_metadata_and_package_files(self):
        info=subprocess.run(['dpkg-deb','-f',str(self.deb),'Package','Version','Architecture','Depends'],check=True,capture_output=True,text=True).stdout
        self.assertIn('Package: foamlsn',info);self.assertIn('Architecture: amd64',info)
        self.assertIn('python3 (>= 3.12)',info);self.assertIn('python3-tk',info)
        target=self.folder/'debian';subprocess.run(['dpkg-deb','-x',str(self.deb),str(target)],check=True)
        self.assertTrue((target/'usr/share/applications/io.github.Ig80r.FoamLSN.desktop').is_file())
        app=target/'opt/foamlsn'
        result=subprocess.run([str(app/'bin/foamlsn'),'--version'],env=self.env,check=True,capture_output=True,text=True)
        self.assertIn('FoamLSN '+__version__,result.stdout)
        self.assertFalse((app/'workspace').exists())

    def test_install_update_and_uninstall_preserve_user_projects(self):
        if os.geteuid()==0:self.skipTest('Per-user install intentionally rejects root')
        result=self.install();self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        project=self.prefix/'my-project.json';project.write_text('preserve this project')
        workspace=Path(self.env['XDG_DATA_HOME'])/'foamlsn/workspace';workspace.mkdir(parents=True)
        (workspace/'data.txt').write_text('keep')
        self.assertEqual(self.install().returncode,0)
        self.assertEqual(project.read_text(),'preserve this project')
        version=subprocess.run([str(self.bin/'foamlsn'),'--version'],env=self.env,check=True,capture_output=True,text=True)
        self.assertIn('FoamLSN',version.stdout)
        subprocess.run([str(self.bin/'foamlsn-uninstall')],env=self.env,check=True,capture_output=True,text=True)
        self.assertEqual(project.read_text(),'preserve this project')
        self.assertEqual((workspace/'data.txt').read_text(),'keep')
        self.assertFalse((self.bin/'foamlsn').exists())
        self.assertFalse((self.desktop/'io.github.Ig80r.FoamLSN.desktop').exists())

    def test_tampered_payload_is_rejected_before_installing(self):
        bad=self.folder/'tampered.run';data=self.installer.read_bytes();bad.write_bytes(data[:-1]+bytes([data[-1]^1]))
        target=self.folder/'bad-extraction'
        result=subprocess.run(['sh',str(bad),'--extract',str(target)],env=self.env,text=True,capture_output=True)
        self.assertNotEqual(result.returncode,0);self.assertIn('checksum',result.stderr)
        self.assertFalse(self.prefix.exists())
        self.assertFalse(any(target.rglob('*')))

    def test_unmanaged_directory_and_command_are_not_overwritten(self):
        self.prefix.mkdir();sentinel=self.prefix/'keep.txt';sentinel.write_text('original')
        self.assertNotEqual(self.install().returncode,0);self.assertEqual(sentinel.read_text(),'original')
        other=self.folder/'other';self.bin.mkdir();command=self.bin/'foamlsn';command.write_text('unrelated command')
        result=subprocess.run(['sh',str(self.installer),'--prefix',str(other),'--bin-dir',str(self.bin),'--desktop-dir',str(self.desktop)],
                              env=self.env,text=True,capture_output=True,timeout=30)
        self.assertNotEqual(result.returncode,0);self.assertEqual(command.read_text(),'unrelated command')

    def test_prebuilt_libraries_load_without_a_compiler(self):
        target=self.folder/'extracted'
        subprocess.run(['sh',str(self.installer),'--extract',str(target)],env=self.env,check=True,capture_output=True)
        env={**self.env,'PATH':'/nonexistent','PYTHONPATH':str(target)}
        script='from foamstudio.native import renderer; from foamstudio.native_cuts import library; assert renderer() is not None; assert library() is not None'
        subprocess.run([sys.executable,'-c',script],env=env,cwd=self.folder,check=True,capture_output=True,text=True)

    def test_published_checksum_list_matches_artifacts(self):
        for row in self.checksums.read_text().splitlines():
            digest,name=row.split('  ',1)
            self.assertEqual(hashlib.sha256((self.installer.parent/name).read_bytes()).hexdigest(),digest)


class WorkspaceTests(unittest.TestCase):
    def test_cli_and_environment_workspace_override_the_program_folder(self):
        from unittest.mock import patch
        from foamstudio.__main__ import main
        with TemporaryDirectory() as folder:
            target=Path(folder)/'user-projects'
            for arguments,environment in ((['foamstudio','--workspace',str(target)],{}),
                                          (['foamstudio'],{'FOAMLSN_WORKSPACE':str(target)})):
                with patch('sys.argv',arguments),patch.dict(os.environ,environment),\
                     patch('foamstudio.__main__.installation',return_value={}),\
                     patch('foamstudio.ui.launch',return_value=0) as launch:
                    self.assertEqual(main(),0)
                    self.assertEqual(launch.call_args.kwargs['workspace'],target)


if __name__=='__main__':unittest.main()
