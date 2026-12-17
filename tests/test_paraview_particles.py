import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from foamstudio.cfdem import paraview_case
from foamstudio.ui import Studio


class ParaViewParticleTests(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.case=Path(folder.name)
        mesh=self.case/'CFD/constant/polyMesh';mesh.mkdir(parents=True);(mesh/'points').touch()
        (self.case/'cfdem-input.json').write_text(json.dumps({'dem_dt_s':.00001,'diameter_m':.002}))

    def test_native_dump_is_exported_even_without_preloaded_markers_and_includes_empty_frames(self):
        post=self.case/'DEM/post';post.mkdir(parents=True)
        header='ITEM: TIMESTEP\n{step}\nITEM: NUMBER OF ATOMS\n{count}\nITEM: BOX BOUNDS ff ff ff\n0 1\n0 1\n0 1\nITEM: ATOMS id x y z vx vy vz radius\n'
        (post/'particles.lammpstrj').write_text(header.format(step=100,count=1)+'7 .1 .2 .3 0 1 0 .001\n'+header.format(step=200,count=0))
        marker,(series,)=paraview_case(self.case,['0.001','0.002'],{},[])
        frames=ElementTree.parse(series).findall('./Collection/DataSet')
        self.assertEqual([frame.get('timestep') for frame in frames],['0.001','0.002'])
        first=ElementTree.parse(series.parent/frames[0].get('file')).find('./PolyData/Piece')
        last=ElementTree.parse(series.parent/frames[1].get('file')).find('./PolyData/Piece')
        self.assertEqual(first.find("./PointData/DataArray[@Name='ID']").text,'7')
        self.assertEqual(first.find("./PointData/DataArray[@Name='Raio_m']").text,'0.001')
        self.assertEqual(last.get('NumberOfPoints'),'0')
        self.assertTrue((series.parent/'abrir_foamlsn.py').read_bytes().isascii())
        studio=SimpleNamespace(settings={'paraview_executable':sys.executable},_persist_settings=lambda:None)
        with patch('foamstudio.ui.subprocess.Popen') as launch:
            Studio._launch_paraview(studio,marker,additional_data=(series,))
        self.assertEqual(launch.call_args.args[0],[sys.executable,'--script='+str((series.parent/'abrir_foamlsn.py').resolve())])

    def test_latest_cfd_and_a_cached_final_marker_do_not_discard_dem_history(self):
        post=self.case/'DEM/post';post.mkdir(parents=True)
        header='ITEM: TIMESTEP\n{step}\nITEM: NUMBER OF ATOMS\n1\nITEM: BOX BOUNDS ff ff ff\n0 1\n0 1\n0 1\nITEM: ATOMS id x y z vx vy vz radius\n'
        dump=''.join(header.format(step=step)+f'7 {x} .2 .3 1 0 0 .001\n'
                     for step,x in ((0,.1),(100,.2),(200,.3),(300,.4)))
        (post/'particles.lammpstrj').write_text(dump)
        for time in ('0','0.001','0.002'):
            frame=self.case/'CFD/processor0'/time;frame.mkdir(parents=True)
            for field in ('U','p'):(frame/field).touch()
        from foamstudio.cfdem import DemParticle
        cached={'0.002':(DemParticle(7,(.3,.2,.3),(1,0,0),.001),)}
        _,(series,)=paraview_case(self.case,['0','0.002'],{'0.002':((.3,.2,.3),)},[],trajectory=cached)
        frames=ElementTree.parse(series).findall('./Collection/DataSet')
        self.assertEqual([frame.get('timestep') for frame in frames],['0','0.001','0.002'])
        coordinates=[ElementTree.parse(series.parent/f.get('file')).find('./PolyData/Piece/Points/DataArray').text for f in frames]
        self.assertEqual(coordinates,['0.1 0.2 0.3','0.2 0.2 0.3','0.3 0.2 0.3'])
        self.assertIn('"decomposed": true',(series.parent/'abrir_foamlsn.py').read_text())

    def test_gui_startup_without_file_uses_the_generated_case_directory(self):
        _,(series,)=paraview_case(self.case,['0.1'],{'0.1':((.1,.2,.3),)},[])
        script=(series.parent/'abrir_foamlsn.py').read_text(encoding='ascii')
        prologue=script.split('from paraview.simple import *',1)[0]
        namespace={}
        exec(compile(prologue,'ParaView --script','exec'),namespace)
        self.assertEqual(namespace['folder'],series.parent.resolve())
        moved=self.case/'exportado com acento \u00e7'/'abrir_foamlsn.py'
        namespace={'__file__':str(moved)}
        exec(compile(prologue,str(moved),'exec'),namespace)
        self.assertEqual(namespace['folder'],moved.parent.resolve())

    def test_legacy_positions_receive_the_configured_physical_radius(self):
        _,(series,)=paraview_case(self.case,['0.1'],{'0.1':((.1,.2,.3),)},[(.1,0,-1,0)])
        frame=ElementTree.parse(series).find('./Collection/DataSet')
        piece=ElementTree.parse(series.parent/frame.get('file')).find('./PolyData/Piece')
        self.assertEqual(piece.find("./PointData/DataArray[@Name='Raio_m']").text,'0.001')


if __name__=='__main__':unittest.main()
