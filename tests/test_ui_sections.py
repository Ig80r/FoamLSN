import tkinter as tk
import unittest
from types import SimpleNamespace
from tkinter import ttk
from unittest.mock import patch

from foamstudio.particle_editor import MODES, PATTERNS, ParticleEditor
from foamstudio.project import Box, DemSettings, Project
from foamstudio.ui_sections import ScrollForm, SectionTabs


class ResponsiveUiTests(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(str(error))
        self.addCleanup(self.root.destroy)
        self.root.geometry('1000x735')
        self.errors = []
        self.root.report_callback_exception = lambda *error: self.errors.append(error)

    def editor(self, dem=None):
        dem = dem or DemSettings(particles=3,insertion_pattern='line',insertion_extent_m=(.2,.1,.01))
        studio = SimpleNamespace(worker=None,dem_settings=dem,_save_insertion_template=lambda:None,
                                 _schedule_preview=lambda:None)
        editor = ParticleEditor(self.root,studio)
        editor.pack(fill='both',expand=True)
        editor.set_project(Project('Preview',Box(1,1,.01),dem=dem))
        self.root.update()
        return editor

    def test_section_selection_and_removal_keep_the_correct_page_visible(self):
        tabs = SectionTabs(self.root)
        tabs.pack(fill='both',expand=True)
        first,second = ttk.Frame(tabs),ttk.Frame(tabs)
        tabs.add(first,text='Fluido',description='Fluid properties')
        tabs.add(second,text='Partículas',description='Particle insertion')
        self.root.update()
        tabs.buttons[str(second)].invoke()
        self.root.update()
        self.assertEqual(tabs.select(),str(second))
        self.assertTrue(second.winfo_ismapped())
        self.assertFalse(first.winfo_ismapped())
        self.assertEqual(tabs.description.get(),'Particle insertion')
        self.assertEqual(tabs.buttons[str(second)].cget('style'),'Selected.Section.TButton')
        tabs.forget(second)
        self.root.update()
        self.assertEqual(tabs.select(),str(first))
        self.assertTrue(first.winfo_ismapped())
        self.assertEqual(self.errors,[])

    def test_section_controls_wrap_without_truncating_labels(self):
        tabs = SectionTabs(self.root)
        tabs.pack(fill='both',expand=True)
        for title in ('Geometria','Física','Execução','Resultados'):
            tabs.add(ttk.Frame(tabs),text=title)
        self.root.geometry('350x500')
        self.root.update()
        self.assertLess(tabs.columns,4)
        for button in tabs.buttons.values():
            self.assertGreaterEqual(button.winfo_width(),button.winfo_reqwidth())
        self.assertEqual(self.errors,[])

    def test_pointer_wheel_scrolls_form_without_changing_a_selector(self):
        form = ScrollForm(self.root)
        form.pack(fill='both',expand=True)
        choice = ttk.Combobox(form.body,values=('One','Two'),state='readonly')
        choice.current(0)
        choice.pack(fill='x')
        for index in range(50):
            ttk.Entry(form.body).pack(fill='x',pady=5)
        self.root.update()
        before = form.canvas.yview()
        choice.event_generate('<MouseWheel>',delta=-120)
        self.root.update()
        self.assertGreater(form.canvas.yview()[0],before[0])
        self.assertEqual(choice.get(),'One')

    def test_only_applicable_insertion_controls_are_shown(self):
        editor = self.editor()
        self.assertFalse(editor.field_rows['rate'].winfo_ismapped())
        self.assertFalse(editor.field_rows['every'].winfo_ismapped())
        self.assertTrue(editor.field_rows['axis'].winfo_manager())
        self.assertFalse(editor.field_rows['seed'].winfo_manager())
        editor.mode.set(MODES['per_steps'])
        self.root.update()
        self.assertTrue(editor.field_rows['batch'].winfo_manager())
        self.assertTrue(editor.field_rows['every'].winfo_manager())
        self.assertFalse(editor.field_rows['rate'].winfo_manager())
        editor.values['rate'].set('invalid inactive value')
        self.assertEqual(editor.read().insertion_mode,'per_steps')
        editor.vector_values['origin'][0].set('.7')
        self.assertAlmostEqual(editor.read().insertion_origin_m[0],.7)
        self.assertNotIn(MODES['script'],editor.mode_selector.cget('values'))

    def test_compact_layout_keeps_apply_available_and_uses_vertical_space(self):
        editor = self.editor()
        self.assertFalse(editor.compact)
        self.root.geometry('620x700')
        self.root.update()
        self.assertTrue(editor.compact)
        self.assertEqual(int(editor.display.grid_info()['row']),0)
        self.assertEqual(int(editor.sidebar.grid_info()['row']),1)
        button = editor.apply_button
        self.assertTrue(button.winfo_ismapped())
        self.assertLessEqual(button.winfo_rooty()+button.winfo_height(),self.root.winfo_rooty()+self.root.winfo_height())
        self.assertEqual(self.errors,[])

    def test_cloud_drag_translates_existing_points_without_regenerating_them(self):
        editor = self.editor(DemSettings(particles=50,insertion_pattern='cloud',insertion_extent_m=(.1,.1,.01)))
        snapshot = editor.snapshot()
        with patch('foamstudio.particle_editor.insertion_plan',side_effect=AssertionError('regenerated during drag')):
            editor.translate((.1,.05,0),0,snapshot)
        for previous,after in zip(snapshot[1],editor.events):
            self.assertAlmostEqual(after[1][0]-previous[1][0],.1)
            self.assertAlmostEqual(after[1][1]-previous[1][1],.05)
        self.assertEqual(self.errors,[])


if __name__=='__main__':
    unittest.main()
