import importlib.util
import math
from pathlib import Path
from types import SimpleNamespace
import unittest

from foamstudio.cfdem_periodic import periodic_axes
from foamstudio.project import Project


def script_module():
    spec=importlib.util.spec_from_file_location('cheesecake_example',Path('examples/cheesecake_periodico_2d.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module


class CheesecakeScriptTests(unittest.TestCase):
    def test_buffers_and_seam_images_preserve_porosity_and_periodicity(self):
        module=script_module();centres=module.gerar_centros()
        project=module.build(Project('test'))
        r=module.DIAMETRO_GRAO/2
        self.assertEqual(centres,module.gerar_centros())
        self.assertEqual(len(centres),49)
        self.assertEqual(len(project.solids),len(centres))
        self.assertIsNone(project.profile)
        self.assertTrue(all(s.kind=='circle' for s in project.solids))
        from foamstudio.periodic_geometry import solid_images,crosses_periodic
        self.assertTrue(crosses_periodic(project))
        self.assertEqual(sum(len(solid_images(project,s))>1 for s in project.solids),7)
        self.assertEqual(len(project.periodic_translations()),1)
        self.assertTrue(all(x-r>=module.ENTRADA_LIVRE and x+r<=module.ENTRADA_LIVRE+module.COMPRIMENTO_POROSO for x,y in centres))
        self.assertTrue(all(module.distancia_periodica(a,b)>=2*r+module.FOLGA_ENTRE_GRAOS for i,a in enumerate(centres) for b in centres[:i]))
        for first,second,shift in project.periodic_translations():
            self.assertAlmostEqual(shift[0],0)
            self.assertAlmostEqual(shift[1],module.ALTURA)
        self.assertEqual(project.geometry.planar,True)
        self.assertEqual(project.mesh.nz,1)
        self.assertEqual(project.boundaries.faces,('inlet','outlet','cyclic','cyclic','wall','wall'))
        self.assertTrue(any(s.y-s.a<0 for s in project.solids))
        self.assertEqual(len({s.name for s in project.solids}),49)

    def test_invalid_seam_density_is_reported(self):
        module=script_module();module.GRAOS_NA_COSTURA=100
        with self.assertRaises(ValueError):module.gerar_centros()


class PartialPeriodicTests(unittest.TestCase):
    def mesh(self,upper_shift=0):
        return SimpleNamespace(low=(0,0,0),high=(2,2,1),
            points=((0,0,0),(1,0,0),(1,0,1),(0,0,1),
                    (upper_shift,2,0),(upper_shift,2,1),(1+upper_shift,2,1),(1+upper_shift,2,0)),
            faces=((0,1,2,3),(4,5,6,7)),patches={'lower':(0,),'upper':(1,)})

    def test_matching_cut_fluid_faces_are_allowed_explicitly(self):
        roles={'lower':'cyclic','upper':'cyclic'}
        with self.assertRaises(ValueError):periodic_axes(self.mesh(),roles)
        self.assertEqual(periodic_axes(self.mesh(),roles,allow_partial=True),(False,True,False))

    def test_equal_area_with_unmatched_cutouts_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'recortes'):
            periodic_axes(self.mesh(.25),{'lower':'cyclic','upper':'cyclic'},allow_partial=True)


if __name__=='__main__':unittest.main()
