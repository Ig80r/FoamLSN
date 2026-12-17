from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from foamstudio.geometry_script import run_geometry_script, run_particle_script
from foamstudio.project import Project


class IsolatedScriptRuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary=TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.root=Path(temporary.name)
        self.popen=subprocess.Popen

    def isolated(self,command,**kwargs):
        # -I reproduces the private runtime ignoring cwd and PYTHONPATH.
        return self.popen([command[0],'-I',*command[1:]],**kwargs)

    def test_geometry_uses_the_parent_package_with_isolated_python(self):
        import foamstudio
        script=self.root/'geometry.py'
        script.write_text('from dataclasses import replace\nimport foamstudio\n'
                          'from pathlib import Path\n'
                          'def build(project):\n'
                          f'    assert Path(foamstudio.__file__).resolve() == Path({str(Path(foamstudio.__file__).resolve())!r})\n'
                          '    return replace(project,name="isolated geometry",mesh=replace(project.mesh,remesh_import=False))\n')
        with patch('foamstudio.geometry_script.subprocess.Popen',side_effect=self.isolated):
            project=run_geometry_script(script,Project('source'),lambda _:None,Event(),workspace=self.root)
        self.assertEqual(project.name,'isolated geometry')

    def test_particle_script_uses_the_current_schema_in_isolated_python(self):
        script=self.root/'particles.py'
        script.write_text('def particles(project):\n    return [(0.2,0.1)]\n')
        with patch('foamstudio.geometry_script.subprocess.Popen',side_effect=self.isolated):
            project=run_particle_script(script,Project('source'),lambda _:None,Event(),workspace=self.root)
        self.assertEqual(project.dem.positions_m,((.2,.1),))


if __name__=='__main__':unittest.main()
