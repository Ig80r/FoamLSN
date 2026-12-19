# Inventário da interface de origem

Os links indicam o código reutilizado pela edição Qt. A lista de chamadas inclui definições em laços. Os nomes de comandos dinâmicos e as condições de disponibilidade permanecem no controlador original. O instalador Windows é um programa separado.

## Interface e controle

[ui.py](../foamstudio/ui.py), [ui_sections.py](../foamstudio/ui_sections.py), [assembly_ui.py](../foamstudio/assembly_ui.py), [boundary_view.py](../foamstudio/boundary_view.py), [cfdem_ui.py](../foamstudio/cfdem_ui.py), [flow_model_ui.py](../foamstudio/flow_model_ui.py), [fluid_tools.py](../foamstudio/fluid_tools.py), [gravity_ui.py](../foamstudio/gravity_ui.py), [loading.py](../foamstudio/loading.py), [particle_editor.py](../foamstudio/particle_editor.py), [viewport.py](../foamstudio/viewport.py), [analysis_views.py](../foamstudio/analysis_views.py), [volume_view.py](../foamstudio/volume_view.py), [gpu_view.py](../foamstudio/gpu_view.py), [result_png.py](../foamstudio/result_png.py), [result_style.py](../foamstudio/result_style.py), [windows_setup.py](../foamstudio/windows_setup.py)

## Geometria e interação

[geometry.py](../foamstudio/geometry.py), [geometry_script.py](../foamstudio/geometry_script.py), [manipulation.py](../foamstudio/manipulation.py), [shape_presets.py](../foamstudio/shape_presets.py), [paths.py](../foamstudio/paths.py), [history.py](../foamstudio/history.py), [domain_edit.py](../foamstudio/domain_edit.py), [navigation.py](../foamstudio/navigation.py), [surfaces.py](../foamstudio/surfaces.py), [periodic_geometry.py](../foamstudio/periodic_geometry.py), [cad3d.py](../foamstudio/cad3d.py)

## Caso, física e execução

[project.py](../foamstudio/project.py), [backend.py](../foamstudio/backend.py), [bridge.sh](../foamstudio/bridge.sh), [simulation.py](../foamstudio/simulation.py), [run_control.py](../foamstudio/run_control.py), [supervise.py](../foamstudio/supervise.py), [flow_models.py](../foamstudio/flow_models.py), [turbulence.py](../foamstudio/turbulence.py), [fluids.py](../foamstudio/fluids.py), [gravity.py](../foamstudio/gravity.py), [periodic.py](../foamstudio/periodic.py), [__init__.py](../foamstudio/__init__.py), [__main__.py](../foamstudio/__main__.py)

## Acoplamento e partículas

[cfdem.py](../foamstudio/cfdem.py), [cfdem_case.py](../foamstudio/cfdem_case.py), [cfdem_periodic.py](../foamstudio/cfdem_periodic.py), [cfdem_project.py](../foamstudio/cfdem_project.py), [cfdem_sizing.py](../foamstudio/cfdem_sizing.py), [particle_insertion.py](../foamstudio/particle_insertion.py), [cfdem_smoke.sh](../foamstudio/cfdem_smoke.sh)

## Malha

[adaptive.py](../foamstudio/adaptive.py), [adaptive_planar.py](../foamstudio/adaptive_planar.py), [gmsh_import.py](../foamstudio/gmsh_import.py), [gmsh_mesh.py](../foamstudio/gmsh_mesh.py), [local_refine.py](../foamstudio/local_refine.py), [mesh.py](../foamstudio/mesh.py), [mesh_inspection.py](../foamstudio/mesh_inspection.py), [ogrid.py](../foamstudio/ogrid.py), [planar.py](../foamstudio/planar.py), [quality.py](../foamstudio/quality.py), [refinement.py](../foamstudio/refinement.py), [remesh_planar.py](../foamstudio/remesh_planar.py), [section_mesh.py](../foamstudio/section_mesh.py), [snappy.py](../foamstudio/snappy.py)

## Resultados, formatos e renderização

[field_data.py](../foamstudio/field_data.py), [case_fields.py](../foamstudio/case_fields.py), [glyph_sampling.py](../foamstudio/glyph_sampling.py), [exchange.py](../foamstudio/exchange.py), [exports.py](../foamstudio/exports.py), [native.py](../foamstudio/native.py), [native_cuts.py](../foamstudio/native_cuts.py), [paraview_scene.py](../foamstudio/paraview_scene.py), [planar_view.py](../foamstudio/planar_view.py), [raster.py](../foamstudio/raster.py), [solution_results.py](../foamstudio/solution_results.py), [stream_periodic.py](../foamstudio/stream_periodic.py), [streamlines.py](../foamstudio/streamlines.py)

## ui.py

- [__init__ · L172](../foamstudio/ui.py#L172) — `self.root.title(f'FoamLSN {__version__}')`
- [_build · L240](../foamstudio/ui.py#L240) — `ttk.Button(header, text='Início', command=lambda: self._switch_mode('home'))`
- [_build · L262](../foamstudio/ui.py#L262) — `self._stage('Geometria')`
- [_build · L263](../foamstudio/ui.py#L263) — `self._stage('Malha')`
- [_build · L264](../foamstudio/ui.py#L264) — `self._stage('Física')`
- [_build · L265](../foamstudio/ui.py#L265) — `self._stage('Solver')`
- [_build · L266](../foamstudio/ui.py#L266) — `self._stage('Resultados')`
- [_build · L271](../foamstudio/ui.py#L271) — `ttk.Button(rail, text=f'{icon}   {label}', style='Rail.TButton', width=14, command=lambda target=pane: self.tabs.select(target))`
- [_build_home · L322](../foamstudio/ui.py#L322) — `ttk.Button(card, text=f'Entrar em {title}', style='Accent.TButton', command=lambda target=mode: self._switch_mode(target))`
- [_switch_mode · L338](../foamstudio/ui.py#L338) — `self.root.title(f'{self.project_title.get()} — FoamLSN {__version__}' if self.path else f'FoamLSN {__version__}')`
- [_switch_mode · L346](../foamstudio/ui.py#L346) — `self.root.title(f'FoamLSN {__version__}')`
- [_build_menus · L353](../foamstudio/ui.py#L353) — `ttk.Menubutton(header, text=label, style='Menu.TMenubutton', takefocus=True)`
- [_build_menus · L361](../foamstudio/ui.py#L361) — `files.add_command(label=label, command=command, accelerator=f'Ctrl+{key.upper()}')`
- [_build_menus · L363](../foamstudio/ui.py#L363) — `files.add_command(label='Salvar projeto ZIP…', command=self.bundle_project)`
- [_build_menus · L364](../foamstudio/ui.py#L364) — `files.add_command(label='Importar Gmsh / CAD / STL…', command=self.import_gmsh)`
- [_build_menus · L365](../foamstudio/ui.py#L365) — `files.add_command(label='Exportar geometria / malha…', command=self.export_geometry_dialog)`
- [_build_menus · L366](../foamstudio/ui.py#L366) — `files.add_command(label='Exportar resultados…', command=self._result_export_dialog)`
- [_build_menus · L368](../foamstudio/ui.py#L368) — `files.add_command(label='Sair', command=self.close)`
- [_build_menus · L370](../foamstudio/ui.py#L370) — `edit.add_command(label='Desfazer geometria', command=self.undo_geometry, accelerator='Ctrl+Z', state='disabled')`
- [_build_menus · L372](../foamstudio/ui.py#L372) — `edit.add_command(label='Editar sólido selecionado…', command=self.edit_solid)`
- [_build_menus · L373](../foamstudio/ui.py#L373) — `edit.add_command(label='Girar objeto 2D…', command=self.rotate_solid, accelerator='Ctrl+R')`
- [_build_menus · L375](../foamstudio/ui.py#L375) — `edit.add_command(label='Remover sólido selecionado', command=self.remove_solid)`
- [_build_menus · L376](../foamstudio/ui.py#L376) — `edit.add_command(label='Condições de contorno…', command=self.edit_faces)`
- [_build_menus · L378](../foamstudio/ui.py#L378) — `scripts.add_command(label='Salvar modelo Python…', command=self.save_script_template)`
- [_build_menus · L379](../foamstudio/ui.py#L379) — `scripts.add_command(label='Executar script de geometria…', command=self.apply_geometry_script)`
- [_build_menus · L380](../foamstudio/ui.py#L380) — `scripts.add_command(label='Salvar exemplo de posições DEM', command=self._save_particle_template)`
- [_build_menus · L381](../foamstudio/ui.py#L381) — `scripts.add_command(label='Executar script de partículas', command=self._apply_particle_script)`
- [_build_menus · L383](../foamstudio/ui.py#L383) — `view.add_command(label='Mostrar ou ocultar console', command=self.toggle_console)`
- [_build_menus · L384](../foamstudio/ui.py#L384) — `view.add_command(label='Alternar tema claro/escuro', command=self.toggle_theme)`
- [_build_menus · L385](../foamstudio/ui.py#L385) — `self.menus['Ajuda'].add_command(label='Guia dos modelos', command=self._model_guide)`
- [_build_menus · L386](../foamstudio/ui.py#L386) — `self.menus['Ajuda'].add_command(label='Diagnóstico do OpenFOAM', command=self.diagnose)`
- [_build_menus · L387](../foamstudio/ui.py#L387) — `self.menus['Ajuda'].add_command(label='Diagnóstico da visualização', command=self.visualization_diagnostic)`
- [_build_menus · L388](../foamstudio/ui.py#L388) — `self.menus['Ajuda'].add_command(label='Ensaios CFD–DEM', command=lambda: self._switch_mode('demo'))`
- [_stage · L397](../foamstudio/ui.py#L397) — `self.tabs.add(page, text=title)`
- [_build_geometry · L479](../foamstudio/ui.py#L479) — `self._field(side, 'name', 'Nome')`
- [_build_geometry · L480](../foamstudio/ui.py#L480) — `self._field(side, 'mode', 'Dimensão', ('2D', '3D'))`
- [_build_geometry · L483](../foamstudio/ui.py#L483) — `self._field(side, key, label)`
- [_build_geometry · L495](../foamstudio/ui.py#L495) — `ttk.Button(primitives, text='Adicionar', command=self.add_solid)`
- [_build_geometry · L499](../foamstudio/ui.py#L499) — `ttk.Button(actions, text='Editar', command=self.edit_solid)`
- [_build_geometry · L501](../foamstudio/ui.py#L501) — `ttk.Button(actions, text='Remover', command=self.remove_solid)`
- [_build_geometry · L512](../foamstudio/ui.py#L512) — `ttk.Button(tools, text='Adicionar refino', command=self.add_region)`
- [_build_geometry · L515](../foamstudio/ui.py#L515) — `ttk.Button(region_actions, text='Editar região', command=self.edit_region)`
- [_build_geometry · L517](../foamstudio/ui.py#L517) — `ttk.Button(region_actions, text='Remover região', command=self.remove_region)`
- [_build_geometry · L528](../foamstudio/ui.py#L528) — `ttk.Button(bar, text='Enquadrar', command=self.viewport.fit)`
- [_build_geometry · L529](../foamstudio/ui.py#L529) — `ttk.Button(bar, text='Exportar GEO / MSH / STL', command=self.export_geometry_dialog)`
- [_build_geometry · L539](../foamstudio/ui.py#L539) — `ttk.Button(bar, text='Condições de contorno', command=lambda: self.tabs.select(self.physics))`
- [_build_geometry · L543](../foamstudio/ui.py#L543) — `ttk.Button(cad, text='Montar com formas', style='Accent.TButton', command=self.open_assembly)`
- [_build_geometry · L547](../foamstudio/ui.py#L547) — `ttk.Button(cad, text=axis, width=4, command=lambda v=axis: self.viewport.orient(v))`
- [_build_geometry · L550](../foamstudio/ui.py#L550) — `ttk.Button(cad, text='Caneta · sólido', command=lambda: self.start_drawing('solid'))`
- [_build_geometry · L565](../foamstudio/ui.py#L565) — `ttk.Menubutton(cad, text=label, style='Menu.TMenubutton')`
- [_build_geometry · L568](../foamstudio/ui.py#L568) — `menu.add_command(label=text, command=action)`
- [_build_geometry · L578](../foamstudio/ui.py#L578) — `ttk.Radiobutton(tools, text=text, value=value, variable=self.path_tool, command=self._set_path_tool)`
- [_build_geometry · L580](../foamstudio/ui.py#L580) — `ttk.Button(tools, text='Reta', command=self._straighten_edge)`
- [_build_geometry · L581](../foamstudio/ui.py#L581) — `ttk.Button(tools, text='Excluir nó', command=lambda: self.viewport._draft_command('remove_node'))`
- [_build_geometry · L582](../foamstudio/ui.py#L582) — `ttk.Button(self.draw_controls, text='Aplicar', style='Accent.TButton', command=self.finish_drawing)`
- [_build_geometry · L583](../foamstudio/ui.py#L583) — `ttk.Button(self.draw_controls, text='Desfazer', command=self.undo_vertex)`
- [_build_geometry · L584](../foamstudio/ui.py#L584) — `ttk.Button(self.draw_controls, text='Cancelar', command=self.cancel_drawing)`
- [_build_mesh · L597](../foamstudio/ui.py#L597) — `self._field(side, 'method', 'Método', tuple(mesh_methods(True).values()), choice_width=32)`
- [_build_mesh · L599](../foamstudio/ui.py#L599) — `self._field(side, 'gmsh_algorithm', 'Algoritmo', tuple((name for name, _ in GMSH_ALGORITHMS.values())), choice_width=30)`
- [_build_mesh · L602](../foamstudio/ui.py#L602) — `self._field(side, 'gmsh_size', 'Malha geral (m)')`
- [_build_mesh · L603](../foamstudio/ui.py#L603) — `self._field(side, 'gmsh_wall_size', 'Junto ao sólido (m)')`
- [_build_mesh · L606](../foamstudio/ui.py#L606) — `ttk.Checkbutton(side, text='Refinar junto aos obstáculos', variable=self.refine_obstacles, command=self._schedule_preview)`
- [_build_mesh · L608](../foamstudio/ui.py#L608) — `ttk.Checkbutton(side, text='Refinar paredes externas', variable=self.refine_outer_walls, command=self._outer_refinement_changed)`
- [_build_mesh · L610](../foamstudio/ui.py#L610) — `self._field(side, 'outer_wall_size', 'Tamanho nas paredes externas (m; 0 = auto)')`
- [_build_mesh · L611](../foamstudio/ui.py#L611) — `self._field(side, 'outer_wall_band', 'Faixa junto às paredes externas (m)')`
- [_build_mesh · L613](../foamstudio/ui.py#L613) — `self._field(side, key, label)`
- [_build_mesh · L617](../foamstudio/ui.py#L617) — `self._field(side, key, label)`
- [_build_mesh · L624](../foamstudio/ui.py#L624) — `ttk.Checkbutton(gmsh_tools, text='Recombinar em quadrângulos', variable=self.gmsh_quads, command=self._gmsh_options_changed)`
- [_build_mesh · L627](../foamstudio/ui.py#L627) — `ttk.Button(gmsh_tools, text='Selecionar Gmsh', command=self.choose_gmsh)`
- [_build_mesh · L629](../foamstudio/ui.py#L629) — `ttk.Button(gmsh_tools, command=lambda: self.toggle_periodic(2))`
- [_build_mesh · L631](../foamstudio/ui.py#L631) — `ttk.Button(side, text='Gerar e verificar malha', style='Accent.TButton', command=self.generate)`
- [_build_mesh · L634](../foamstudio/ui.py#L634) — `ttk.Button(side, text='Sugerir resolução pelo escoamento…', command=lambda: suggest_mesh(self))`
- [_build_mesh · L638](../foamstudio/ui.py#L638) — `ttk.Button(actions, text='Cancelar', command=self.cancel.set)`
- [_build_mesh · L640](../foamstudio/ui.py#L640) — `ttk.Button(actions, text='Abrir pasta da malha', command=self.open_case)`
- [_build_mesh · L642](../foamstudio/ui.py#L642) — `ttk.Button(side, text='Verificar malha para partículas', command=self._edit_dem_settings)`
- [_build_mesh · L669](../foamstudio/ui.py#L669) — `ttk.Button(toolbar, text=label, command=action)`
- [_build_mesh · L690](../foamstudio/ui.py#L690) — `ttk.Checkbutton(self.mesh_sections, text='Arestas', variable=self.mesh_edges, command=self._draw_mesh_section)`
- [_build_mesh · L693](../foamstudio/ui.py#L693) — `ttk.Button(self.mesh_sections, text='Inspecionar obstáculos…', command=self._show_obstacle_summary)`
- [_show_obstacle_summary · L739](../foamstudio/ui.py#L739) — `messagebox.showinfo('Obstáculos na malha', self.mesh_obstacle_summary.get(), parent=self.root)`
- [_build_physics · L745](../foamstudio/ui.py#L745) — `self.physics_tabs.add(self.fluid_page, text='Fluido', description='Defina o fluido, suas propriedades e o acoplamento com as partículas.')`
- [_build_physics · L751](../foamstudio/ui.py#L751) — `ttk.Button(setup, text='Biblioteca de fluidos…', command=lambda: select_fluid(self))`
- [_build_physics · L753](../foamstudio/ui.py#L753) — `ttk.Button(setup, text='Partícula e acoplamento', command=self._edit_dem_settings)`
- [_build_physics · L754](../foamstudio/ui.py#L754) — `ttk.Button(setup, text='Posições e saídas DEM', command=self._edit_dem_layout)`
- [_build_physics · L765](../foamstudio/ui.py#L765) — `self._field(setup, key, label, label_width=20)`
- [_build_physics · L768](../foamstudio/ui.py#L768) — `ttk.Button(setup, text='Definir viscosidade dinâmica μ…', command=self._set_dynamic_viscosity)`
- [_build_physics · L770](../foamstudio/ui.py#L770) — `ttk.Button(setup, command=lambda: select_rheology(self))`
- [_build_physics · L773](../foamstudio/ui.py#L773) — `self.physics_tabs.add(mapping, text='Fronteiras', description='Selecione uma face do domínio para definir entrada, saída, parede ou periodicidade.')`
- [_build_physics · L792](../foamstudio/ui.py#L792) — `ttk.Button(tools, text='Periodicidade…', command=self._periodic_dialog)`
- [_build_physics · L794](../foamstudio/ui.py#L794) — `ttk.Button(mapping, text='Configurar face / grupo Gmsh…', command=self._edit_import_groups)`
- [_build_physics · L815](../foamstudio/ui.py#L815) — `ttk.Button(periodic, command=lambda target=axis: self.toggle_periodic(target))`
- [_build_physics · L821](../foamstudio/ui.py#L821) — `self.physics_tabs.add(self.gravity_panel, text='Gravidade', description='Ative ou desative a gravidade e escolha o eixo, o sentido e a intensidade.')`
- [_build_solver · L831](../foamstudio/ui.py#L831) — `self._field(time, 'time_mode', 'Regime', ('Permanente', 'Transiente'), label_width=8, choice_width=12)`
- [_build_solver · L834](../foamstudio/ui.py#L834) — `self._field(model, 'flow_model', 'Modelo', tuple(FLOW_MODELS.values()), label_width=8, choice_width=36)`
- [_build_solver · L837](../foamstudio/ui.py#L837) — `ttk.Button(choices, text='?', width=3, command=self._selected_model_help)`
- [_build_solver · L839](../foamstudio/ui.py#L839) — `ttk.Button(choices, text='Todos os modelos / custo…', command=self._model_guide)`
- [_build_solver · L846](../foamstudio/ui.py#L846) — `ttk.Checkbutton(adaptation, text='Adaptar malha durante o transiente', variable=self.adaptive, command=self._show_solver_adaptation)`
- [_build_solver · L865](../foamstudio/ui.py#L865) — `self._field(setup, 'iterations', 'Iterações / passos', label_width=18)`
- [_build_solver · L866](../foamstudio/ui.py#L866) — `self._field(setup, 'tolerance', 'Tolerância SIMPLE', label_width=18)`
- [_build_solver · L867](../foamstudio/ui.py#L867) — `self._field(setup, 'delta_t', 'Passo de tempo (s)', label_width=18)`
- [_build_solver · L868](../foamstudio/ui.py#L868) — `self._field(setup, 'max_courant', 'Courant alvo (0 = fixo)', label_width=21)`
- [_build_solver · L869](../foamstudio/ui.py#L869) — `self._field(setup, 'outer_correctors', 'Corretores externos', label_width=18)`
- [_build_solver · L870](../foamstudio/ui.py#L870) — `self._field(setup, 'pressure_correctors', 'Corretores de pressão', label_width=18)`
- [_build_solver · L871](../foamstudio/ui.py#L871) — `self._field(setup, 'non_orthogonal', 'Corr. não ortogonais', label_width=18)`
- [_build_solver · L872](../foamstudio/ui.py#L872) — `self._field(setup, 'cores', 'Núcleos da CPU', label_width=18)`
- [_build_solver · L873](../foamstudio/ui.py#L873) — `self._field(setup, 'reconstruction', 'Resultados MPI', tuple(RECONSTRUCTION_MODES.values()), label_width=16, choice_width=21)`
- [_build_solver · L875](../foamstudio/ui.py#L875) — `self._field(setup, 'reconstruction_frames', 'Quadros no FoamStudio', label_width=21)`
- [_build_solver · L879](../foamstudio/ui.py#L879) — `ttk.Checkbutton(setup, text='Usar GPU', variable=self.use_gpu)`
- [_build_solver · L883](../foamstudio/ui.py#L883) — `self._field(setup, 'adapt_interval', 'A cada N passos', label_width=18)`
- [_build_solver · L884](../foamstudio/ui.py#L884) — `self._field(setup, 'adapt_passes', 'Máx. de avaliações', label_width=18)`
- [_build_solver · L885](../foamstudio/ui.py#L885) — `self._field(setup, 'adapt_threshold', 'Limiar ΔU/Uentrada', label_width=18)`
- [_build_solver · L886](../foamstudio/ui.py#L886) — `self._field(setup, 'adapt_gradient', 'Refino (s⁻¹)', label_width=18)`
- [_build_solver · L887](../foamstudio/ui.py#L887) — `self._field(setup, 'adapt_coarsen_gradient', 'Desrefino (s⁻¹)', label_width=18)`
- [_build_solver · L888](../foamstudio/ui.py#L888) — `self._field(setup, 'adapt_refine_percent', 'Limite de refino (%)', label_width=18)`
- [_build_solver · L896](../foamstudio/ui.py#L896) — `ttk.Button(actions, text='Executar simulação', style='Accent.TButton', command=self.simulate)`
- [_build_solver · L898](../foamstudio/ui.py#L898) — `ttk.Button(actions, text='Parar simulação e salvar', command=self.stop_simulation)`
- [_build_solver · L900](../foamstudio/ui.py#L900) — `ttk.Button(actions, text='Cancelar simulação', command=self.cancel.set)`
- [_build_results · L959](../foamstudio/ui.py#L959) — `ttk.Button(summary, text='Abrir pasta da simulação', command=lambda: self.open_case(solution=True))`
- [_build_results · L962](../foamstudio/ui.py#L962) — `ttk.Button(summary, text='Abrir no ParaView', command=self.open_paraview)`
- [_build_results · L964](../foamstudio/ui.py#L964) — `ttk.Button(summary, text='Exportar resultados', style='Accent.TButton', command=self._result_export_dialog)`
- [_build_results · L967](../foamstudio/ui.py#L967) — `ttk.Button(summary, text='Velocidades DEM', command=self._show_dem_history)`
- [_edit_import_groups · L1092](../foamstudio/ui.py#L1092) — `panel_for(self.root, 'Grupos físicos do Gmsh')`
- [_edit_import_groups · L1114](../foamstudio/ui.py#L1114) — `ttk.Button(panel, text='Aplicar condição', command=apply, style='Accent.TButton')`
- [_set_dynamic_viscosity · L1117](../foamstudio/ui.py#L1117) — `simpledialog.askstring('Viscosidade dinâmica', 'Viscosidade dinâmica μ (Pa·s)', parent=self.root)`
- [_set_dynamic_viscosity · L1127](../foamstudio/ui.py#L1127) — `messagebox.showerror('Viscosidade dinâmica', 'Informe densidade e viscosidade positivas e finitas.', parent=self.root)`
- [_pick_boundary · L1153](../foamstudio/ui.py#L1153) — `menu.add_command(label=caption, command=lambda r=role: self._apply_boundary(key, r))`
- [choose_gmsh · L1357](../foamstudio/ui.py#L1357) — `filedialog.askopenfilename(parent=self.root, title='Selecionar executável Gmsh', filetypes=types)`
- [rotate_solid · L1612](../foamstudio/ui.py#L1612) — `simpledialog.askfloat('Girar objetos 2D', 'Incremento anti-horário (graus):', initialvalue=15, parent=self.root)`
- [_solid_dialog · L1635](../foamstudio/ui.py#L1635) — `tk.Toplevel(self.root)`
- [_solid_dialog · L1637](../foamstudio/ui.py#L1637) — `dialog.title('Região de refinamento · ' + PRIMITIVES[solid.kind] if refinement else PRIMITIVES[solid.kind])`
- [_solid_dialog · L1708](../foamstudio/ui.py#L1708) — `ttk.Button(panel, text='Aplicar', style='Accent.TButton', command=apply)`
- [_set_project_controls · L1841](../foamstudio/ui.py#L1841) — `self.physics_tabs.add(self.insertion_panel, text='Partículas', description='Escolha onde e quando inserir. A prévia permite mover a região ou uma partícula com o mouse.')`
- [_periodic_dialog · L2237](../foamstudio/ui.py#L2237) — `panel_for(self.root, 'Periodicidade por translação')`
- [_periodic_dialog · L2295](../foamstudio/ui.py#L2295) — `ttk.Button(panel, text='Aplicar par periódico', style='Accent.TButton', command=apply)`
- [_show_dem_history · L2443](../foamstudio/ui.py#L2443) — `messagebox.showerror('Histórico DEM', str(error), parent=self.root)`
- [_show_dem_history · L2445](../foamstudio/ui.py#L2445) — `panel_for(self.root, 'Velocidades DEM')`
- [_edit_dem_settings · L2466](../foamstudio/ui.py#L2466) — `panel_for(self.root, 'Partículas e acoplamento')`
- [apply · L2566](../foamstudio/ui.py#L2566) — `messagebox.showerror('Partícula e acoplamento', str(error), parent=dialog)`
- [_edit_dem_settings · L2576](../foamstudio/ui.py#L2576) — `ttk.Button(actions, text='Usar passo sugerido', command=lambda: diagnose(True))`
- [_edit_dem_settings · L2577](../foamstudio/ui.py#L2577) — `ttk.Button(actions, text='Aplicar', style='Accent.TButton', command=apply)`
- [_edit_dem_layout · L2608](../foamstudio/ui.py#L2608) — `messagebox.showerror('Posições e saídas DEM', str(error), parent=self.root)`
- [_edit_dem_layout · L2611](../foamstudio/ui.py#L2611) — `panel_for(self.root, 'Posições e saídas DEM')`
- [apply · L2649](../foamstudio/ui.py#L2649) — `messagebox.showerror('Posições e saídas DEM', str(error), parent=dialog)`
- [_edit_dem_layout · L2654](../foamstudio/ui.py#L2654) — `ttk.Button(panel, text='Aplicar', style='Accent.TButton', command=apply)`
- [_save_particle_template · L2657](../foamstudio/ui.py#L2657) — `filedialog.asksaveasfilename(parent=self.root, initialdir=self.workspace, title='Salvar exemplo de posições DEM', initialfile='particulas.py', defaultextension='.py', filetypes=[('Script Python', '*.py')])`
- [_save_particle_template · L2664](../foamstudio/ui.py#L2664) — `messagebox.showerror('Salvar exemplo', str(error), parent=self.root)`
- [_save_insertion_template · L2667](../foamstudio/ui.py#L2667) — `filedialog.asksaveasfilename(parent=self.root, initialdir=self.workspace, title='Salvar inserção programada', initialfile='insercao.py', defaultextension='.py', filetypes=[('Script Python', '*.py')])`
- [_save_insertion_template · L2674](../foamstudio/ui.py#L2674) — `messagebox.showerror('Salvar exemplo', str(error), parent=self.root)`
- [_apply_particle_script · L2680](../foamstudio/ui.py#L2680) — `messagebox.showerror('Script de partículas', str(error), parent=self.root)`
- [_apply_particle_script · L2682](../foamstudio/ui.py#L2682) — `filedialog.askopenfilename(parent=self.root, initialdir=self.workspace, title='Executar script de partículas', filetypes=[('Script Python', '*.py')])`
- [_can_switch · L2844](../foamstudio/ui.py#L2844) — `messagebox.askyesno('Alterações pendentes', 'Descartar as alterações ainda não salvas?')`
- [_load · L2852](../foamstudio/ui.py#L2852) — `messagebox.showerror('Abrir projeto', str(error))`
- [_show_project_name · L2916](../foamstudio/ui.py#L2916) — `self.root.title(f'{project.name} · FoamLSN {__version__}')`
- [new · L2922](../foamstudio/ui.py#L2922) — `filedialog.asksaveasfilename(initialdir=self.workspace, initialfile='Canal retangular.foamstudio.json', defaultextension='.foamstudio.json', title='Novo projeto', filetypes=[('Projeto FoamStudio', '*.foamstudio.json')])`
- [new · L2936](../foamstudio/ui.py#L2936) — `messagebox.showerror('Criar projeto', str(error))`
- [import_gmsh · L2941](../foamstudio/ui.py#L2941) — `filedialog.askopenfilename(parent=self.root, title='Importar Gmsh / CAD / STL', filetypes=[('Gmsh / CAD / STL', '*.msh *.geo *.geo_unrolled *.step *.stp *.brep *.iges *.igs *.stl')])`
- [import_gmsh · L2946](../foamstudio/ui.py#L2946) — `panel_for(self.root, 'Importar do Gmsh')`
- [start · L2960](../foamstudio/ui.py#L2960) — `filedialog.asksaveasfilename(parent=dialog, initialdir=self.workspace, initialfile=f'{source.stem}.foamstudio.json', defaultextension='.foamstudio.json', title='Salvar projeto importado', filetypes=[('Projeto FoamStudio', '*.foamstudio.json')])`
- [start · L2967](../foamstudio/ui.py#L2967) — `messagebox.showerror('Importar do Gmsh', 'Escolha um nome de projeto novo.', parent=dialog)`
- [start · L2974](../foamstudio/ui.py#L2974) — `messagebox.showerror('Importar do Gmsh', str(error), parent=dialog)`
- [start · L2977](../foamstudio/ui.py#L2977) — `filedialog.askopenfilename(parent=dialog, title='Selecione o executável do Gmsh')`
- [import_gmsh · L2999](../foamstudio/ui.py#L2999) — `ttk.Button(panel, text='Importar e verificar', style='Accent.TButton', command=start)`
- [open · L3004](../foamstudio/ui.py#L3004) — `filedialog.askopenfilename(initialdir=self.workspace, title='Abrir projeto', filetypes=[('Projetos FoamStudio', ('*.foamstudio.json', '*.zip')), ('JSON', '*.json'), ('Projeto ZIP', '*.zip')])`
- [open · L3013](../foamstudio/ui.py#L3013) — `filedialog.askdirectory(initialdir=archive.parent, title='Escolha onde restaurar o projeto')`
- [save · L3025](../foamstudio/ui.py#L3025) — `messagebox.showerror('Salvar projeto', str(error))`
- [bundle_project · L3037](../foamstudio/ui.py#L3037) — `messagebox.showerror('Projeto ZIP', str(error))`
- [bundle_project · L3039](../foamstudio/ui.py#L3039) — `filedialog.asksaveasfilename(parent=self.root, title='Salvar projeto ZIP', initialdir=self.path.parent, defaultextension='.zip', initialfile=self.path.name.removesuffix('.foamstudio.json') + '.zip', filetypes=[('Projeto ZIP', '*.zip')])`
- [save_script_template · L3054](../foamstudio/ui.py#L3054) — `filedialog.asksaveasfilename(title='Salvar modelo de script Python', parent=self.root, initialdir=self.workspace, initialfile='canal_com_obstaculo.py', defaultextension='.py', filetypes=[('Script Python', '*.py')])`
- [save_script_template · L3062](../foamstudio/ui.py#L3062) — `messagebox.showerror('Modelo Python', str(error))`
- [apply_geometry_script · L3070](../foamstudio/ui.py#L3070) — `messagebox.showerror('Script de geometria', str(error))`
- [apply_geometry_script · L3072](../foamstudio/ui.py#L3072) — `filedialog.askopenfilename(parent=self.root, title='Executar script Python de geometria', initialdir=self.path.parent, filetypes=[('Script Python', '*.py')])`
- [export_geometry_dialog · L3093](../foamstudio/ui.py#L3093) — `messagebox.showerror('Exportar geometria', str(error), parent=self.root)`
- [export_geometry_dialog · L3105](../foamstudio/ui.py#L3105) — `messagebox.showinfo('Exportar superfície', 'Gere e verifique a malha importada antes de exportar sua superfície.', parent=self.root)`
- [export_geometry_dialog · L3107](../foamstudio/ui.py#L3107) — `panel_for(self.root, 'Exportar geometria / malha')`
- [begin · L3118](../foamstudio/ui.py#L3118) — `filedialog.asksaveasfilename(parent=dialog, title='Exportar geometria / malha', initialdir=self.path.parent, initialfile=self.path.name.removesuffix('.foamstudio.json') + extension, defaultextension=extension, filetypes=[(extension.upper()[1:], '*' + extension)])`
- [begin · L3125](../foamstudio/ui.py#L3125) — `messagebox.showerror('Formato', f'Use a extensão {extension} para esta opção.', parent=dialog)`
- [begin · L3129](../foamstudio/ui.py#L3129) — `filedialog.askopenfilename(parent=dialog, title='Selecione o executável Gmsh')`
- [export_geometry_dialog · L3145](../foamstudio/ui.py#L3145) — `ttk.Button(panel, text='Exportar', style='Accent.TButton', command=begin)`
- [_result_export_dialog · L3150](../foamstudio/ui.py#L3150) — `filedialog.asksaveasfilename(parent=self.root, title='Exportar resultados CFD–DEM', initialdir=self.path.parent, initialfile='resultado-cfdem.zip', defaultextension='.zip', filetypes=[('Resultados ZIP', '*.zip')])`
- [_result_export_dialog · L3164](../foamstudio/ui.py#L3164) — `tk.Toplevel(self.root, background=self.root.cget('background'))`
- [_result_export_dialog · L3165](../foamstudio/ui.py#L3165) — `dialog.title('Exportar resultados')`
- [begin · L3177](../foamstudio/ui.py#L3177) — `filedialog.askdirectory(parent=dialog, title='Escolha a pasta de destino', initialdir=self.path.parent)`
- [_result_export_dialog · L3198](../foamstudio/ui.py#L3198) — `ttk.Button(panel, text='Exportar', style='Accent.TButton', command=begin)`
- [visualization_diagnostic · L3210](../foamstudio/ui.py#L3210) — `messagebox.showinfo('Visualização OpenGL', '\n\n'.join(rows), parent=self.root)`
- [simulate · L3246](../foamstudio/ui.py#L3246) — `messagebox.showerror('Executar CFD–DEM', str(error), parent=self.root)`
- [open_paraview · L3404](../foamstudio/ui.py#L3404) — `messagebox.showerror('ParaView', str(error), parent=self.root)`
- [open_paraview · L3410](../foamstudio/ui.py#L3410) — `panel_for(self.root, 'Abrir transiente adaptativo no ParaView')`
- [open_paraview · L3424](../foamstudio/ui.py#L3424) — `ttk.Button(panel, text='Abrir no ParaView', command=launch_segment)`
- [_launch_paraview · L3441](../foamstudio/ui.py#L3441) — `filedialog.askopenfilename(parent=self.root, title='Selecione o executável do ParaView', filetypes=[('Executável', '*.exe'), ('Todos', '*')])`
- [_launch_paraview · L3449](../foamstudio/ui.py#L3449) — `messagebox.showinfo('Série transiente no ParaView', 'No painel Properties, selecione Case Type → Decomposed Case e clique em Apply.', parent=self.root)`
- [_launch_paraview · L3459](../foamstudio/ui.py#L3459) — `messagebox.showerror('ParaView', str(error))`
- [_open_case_folder · L3476](../foamstudio/ui.py#L3476) — `messagebox.showerror('Abrir pasta do caso', str(error))`

## ui_sections.py

- [_buttons · L62](../foamstudio/ui_sections.py#L62) — `ttk.Button(self.bar, command=lambda page=key: self.select(page), takefocus=True)`

## assembly_ui.py

- [__init__ · L24](../foamstudio/assembly_ui.py#L24) — `tk.Toplevel(parent, background=parent.cget('background'))`
- [__init__ · L25](../foamstudio/assembly_ui.py#L25) — `self.window.title('Montagem de geometria 2D' if self.planar else 'Montagem de geometria 3D')`
- [__init__ · L42](../foamstudio/assembly_ui.py#L42) — `self.groups.add(panel, text=title)`
- [__init__ · L61](../foamstudio/assembly_ui.py#L61) — `ttk.Button(primitives, text='Adicionar forma', command=self._add)`
- [__init__ · L63](../foamstudio/assembly_ui.py#L63) — `ttk.Button(sidebar, text='Trazer domínio e obstáculos atuais', command=self._import)`
- [__init__ · L67](../foamstudio/assembly_ui.py#L67) — `ttk.Button(actions, text=label, command=lambda r=role: self._set_role(r))`
- [__init__ · L70](../foamstudio/assembly_ui.py#L70) — `ttk.Button(edits, text='Desfazer', command=self.undo_geometry, state='disabled')`
- [__init__ · L72](../foamstudio/assembly_ui.py#L72) — `ttk.Button(edits, text='Duplicar', command=self._duplicate)`
- [__init__ · L73](../foamstudio/assembly_ui.py#L73) — `ttk.Button(edits, text='Remover', command=self._remove)`
- [__init__ · L87](../foamstudio/assembly_ui.py#L87) — `ttk.Button(sidebar, text='Atualizar forma', command=self._edit)`
- [__init__ · L101](../foamstudio/assembly_ui.py#L101) — `ttk.Button(toolbar, text='Enquadrar', command=self.canvas.fit)`
- [__init__ · L106](../foamstudio/assembly_ui.py#L106) — `ttk.Button(controls, text=axis, width=4, command=lambda v=axis: self.canvas.orient(v))`
- [__init__ · L110](../foamstudio/assembly_ui.py#L110) — `ttk.Button(footer, text='Construir geometria', style='Accent.TButton', command=self._build)`
- [__init__ · L111](../foamstudio/assembly_ui.py#L111) — `ttk.Button(footer, text='Guardar formas', command=self._keep)`
- [__init__ · L112](../foamstudio/assembly_ui.py#L112) — `ttk.Button(footer, text='Cancelar', command=self.window.destroy)`
- [__init__ · L118](../foamstudio/assembly_ui.py#L118) — `ttk.Button(rotate_bar, text=f'{degrees:+}°', width=5, command=lambda d=degrees: self._rotate(d))`
- [__init__ · L131](../foamstudio/assembly_ui.py#L131) — `ttk.Checkbutton(options, text='Ver através do domínio', variable=self.transparent, command=self._paint)`

## cfdem_ui.py

- [__init__ · L42](../foamstudio/cfdem_ui.py#L42) — `setup_tabs.add(pane, text=title)`
- [__init__ · L48](../foamstudio/cfdem_ui.py#L48) — `ttk.Button(geometry, text='Usar caixa de um projeto CFD', command=self._import_box)`
- [__init__ · L70](../foamstudio/cfdem_ui.py#L70) — `ttk.Button(form, text='Executar CFD-DEM', style='Accent.TButton', command=self._run)`
- [__init__ · L72](../foamstudio/cfdem_ui.py#L72) — `ttk.Button(form, text='Verificar ambiente', command=self._probe)`
- [__init__ · L74](../foamstudio/cfdem_ui.py#L74) — `ttk.Button(form, text='Parar e salvar resultado', command=studio.stop_simulation, state='disabled')`
- [__init__ · L76](../foamstudio/cfdem_ui.py#L76) — `ttk.Button(form, text='Cancelar execução', command=studio.cancel.set, state='disabled')`
- [__init__ · L83](../foamstudio/cfdem_ui.py#L83) — `self.tabs.add(results, text='Resultados')`
- [__init__ · L84](../foamstudio/cfdem_ui.py#L84) — `self.tabs.add(self.log_page, text='Console')`
- [__init__ · L88](../foamstudio/cfdem_ui.py#L88) — `ttk.Button(actions, text='Abrir resultado', command=self._open_result)`
- [__init__ · L90](../foamstudio/cfdem_ui.py#L90) — `ttk.Button(actions, text='Abrir pasta do caso', command=self._open_case, state='disabled')`
- [__init__ · L92](../foamstudio/cfdem_ui.py#L92) — `ttk.Button(actions, text='Abrir no ParaView', command=self._open_paraview, state='disabled')`
- [__init__ · L100](../foamstudio/cfdem_ui.py#L100) — `self.result_tabs.add(self.field_viewer, text='Campos do fluido')`
- [__init__ · L101](../foamstudio/cfdem_ui.py#L101) — `self.result_tabs.add(table, text='Velocidade da partícula')`
- [_import_box · L136](../foamstudio/cfdem_ui.py#L136) — `filedialog.askopenfilename(parent=self, initialdir=self.studio.workspace, title='Carregar caixa de projeto CFD', filetypes=[('Projeto FoamLSN', '*.foamstudio.json')])`
- [_import_box · L146](../foamstudio/cfdem_ui.py#L146) — `messagebox.showerror('Importar caixa', str(error), parent=self)`
- [_probe · L184](../foamstudio/cfdem_ui.py#L184) — `messagebox.showerror('Perfil CFDEM', str(error), parent=self)`
- [_run · L213](../foamstudio/cfdem_ui.py#L213) — `messagebox.showerror('Configuração CFD–DEM', str(error), parent=self)`
- [_run · L215](../foamstudio/cfdem_ui.py#L215) — `filedialog.asksaveasfilename(parent=self, title='Nome da nova pasta do caso CFD–DEM', initialdir=self.studio.workspace, initialfile='cfd-dem')`
- [_run · L221](../foamstudio/cfdem_ui.py#L221) — `messagebox.showerror('Caso CFD–DEM', 'Escolha um nome de pasta ainda disponível.', parent=self)`
- [_open_result · L244](../foamstudio/cfdem_ui.py#L244) — `filedialog.askopenfilename(parent=self, initialdir=self.studio.workspace, title='Abrir resultado CFD–DEM', filetypes=[('Resultado CFD–DEM', 'cfdem-result.json')])`
- [_open_result · L251](../foamstudio/cfdem_ui.py#L251) — `messagebox.showerror('Resultado CFD–DEM', str(error), parent=self)`
- [_open_paraview · L264](../foamstudio/cfdem_ui.py#L264) — `messagebox.showerror('ParaView', str(error), parent=self)`

## flow_model_ui.py

- [show_model_help · L8](../foamstudio/flow_model_ui.py#L8) — `window.title('Ajuda · ' + item.name)`
- [show_model_help · L23](../foamstudio/flow_model_ui.py#L23) — `ttk.Button(panel, text='Fechar', command=window.destroy)`
- [__init__ · L31](../foamstudio/flow_model_ui.py#L31) — `self.title('Modelos de escoamento · menor → maior custo típico')`
- [__init__ · L55](../foamstudio/flow_model_ui.py#L55) — `ttk.Button(actions, text='Fechar', command=self.destroy)`
- [__init__ · L56](../foamstudio/flow_model_ui.py#L56) — `ttk.Button(actions, text='Usar modelo', style='Accent.TButton', command=self.apply)`

## fluid_tools.py

- [panel_for · L11](../foamstudio/fluid_tools.py#L11) — `tk.Toplevel(root)`
- [panel_for · L12](../foamstudio/fluid_tools.py#L12) — `dialog.title(title)`
- [select_fluid · L21](../foamstudio/fluid_tools.py#L21) — `panel_for(studio.root, 'Biblioteca de fluidos')`
- [select_fluid · L67](../foamstudio/fluid_tools.py#L67) — `ttk.Button(actions, text='Fluido personalizado', command=custom)`
- [select_fluid · L68](../foamstudio/fluid_tools.py#L68) — `ttk.Button(actions, text='Aplicar fluido', style='Accent.TButton', command=apply)`
- [select_rheology · L72](../foamstudio/fluid_tools.py#L72) — `panel_for(studio.root, 'Modelo reológico')`
- [apply · L103](../foamstudio/fluid_tools.py#L103) — `messagebox.showerror('Modelo reológico', str(error), parent=dialog)`
- [select_rheology · L111](../foamstudio/fluid_tools.py#L111) — `ttk.Button(panel, text='Aplicar modelo', style='Accent.TButton', command=apply)`
- [suggest_mesh · L118](../foamstudio/fluid_tools.py#L118) — `messagebox.showerror('Sugestão de malha', str(error), parent=studio.root)`
- [suggest_mesh · L121](../foamstudio/fluid_tools.py#L121) — `panel_for(studio.root, 'Sugestão de malha')`
- [apply · L166](../foamstudio/fluid_tools.py#L166) — `messagebox.askyesno('Sugestão de malha', 'A estimativa excede cinco milhões de células. Aplicar mesmo assim?', parent=dialog)`
- [suggest_mesh · L174](../foamstudio/fluid_tools.py#L174) — `ttk.Button(panel, text='Aplicar tamanhos', style='Accent.TButton', command=apply)`

## gravity_ui.py

- [__init__ · L26](../foamstudio/gravity_ui.py#L26) — `ttk.Checkbutton(body, text='Ativar gravidade neste caso', variable=self.enabled)`

## particle_editor.py

- [__init__ · L125](../foamstudio/particle_editor.py#L125) — `ttk.Button(footer, text='Aplicar inserção', command=self.apply, style='Accent.TButton')`
- [__init__ · L130](../foamstudio/particle_editor.py#L130) — `ttk.Button(scripts, text='Importar Python…', command=self.import_script)`
- [__init__ · L131](../foamstudio/particle_editor.py#L131) — `ttk.Button(scripts, text='Exemplo Python…', command=studio._save_insertion_template)`
- [__init__ · L234](../foamstudio/particle_editor.py#L234) — `ttk.Button(views, text=name, width=3, command=lambda v=name: self.view.orient(v))`
- [__init__ · L235](../foamstudio/particle_editor.py#L235) — `ttk.Button(title, text='Ver domínio', command=self.view.fit)`
- [__init__ · L236](../foamstudio/particle_editor.py#L236) — `ttk.Button(title, text='Ver partículas', command=self.focus_particles)`
- [apply · L537](../foamstudio/particle_editor.py#L537) — `messagebox.showerror('Inserção de partículas', str(error), parent=self)`

## analysis_views.py

- [__init__ · L255](../foamstudio/analysis_views.py#L255) — `ttk.Checkbutton(appearance, text='Malha', variable=self.edges, command=self.redraw)`
- [__init__ · L256](../foamstudio/analysis_views.py#L256) — `ttk.Checkbutton(appearance, text='Linhas de corrente', variable=self.streamlines, state='disabled', command=self.refresh)`
- [__init__ · L259](../foamstudio/analysis_views.py#L259) — `ttk.Button(appearance, text='Traçado…', command=self._edit_streamlines)`
- [__init__ · L261](../foamstudio/analysis_views.py#L261) — `ttk.Button(appearance, text='Enquadrar', command=self.fit)`
- [__init__ · L269](../foamstudio/analysis_views.py#L269) — `ttk.Checkbutton(presentation, text='Vetores de velocidade', variable=self.glyphs, command=self.refresh)`
- [__init__ · L271](../foamstudio/analysis_views.py#L271) — `ttk.Button(presentation, text='Aparência…', command=lambda: settings(self))`
- [__init__ · L272](../foamstudio/analysis_views.py#L272) — `ttk.Button(presentation, text='Exportar PNG…', command=lambda: export_png(self))`
- [__init__ · L275](../foamstudio/analysis_views.py#L275) — `ttk.Button(self.volume_bar, text=axis, width=4, command=lambda direction=axis: self.volume.orient(direction))`
- [__init__ · L288](../foamstudio/analysis_views.py#L288) — `ttk.Checkbutton(self.volume_bar, text='Luz', variable=self.volume_light, command=self.redraw)`
- [__init__ · L293](../foamstudio/analysis_views.py#L293) — `ttk.Button(transport, text='‹', width=3, command=lambda: self.step(-1))`
- [__init__ · L294](../foamstudio/analysis_views.py#L294) — `ttk.Button(transport, text='▶ Reproduzir', width=14, command=self.toggle_play)`
- [__init__ · L295](../foamstudio/analysis_views.py#L295) — `ttk.Button(transport, text='›', width=3, command=lambda: self.step(1))`
- [_edit_streamlines · L622](../foamstudio/analysis_views.py#L622) — `tk.Toplevel(self)`
- [_edit_streamlines · L627](../foamstudio/analysis_views.py#L627) — `dialog.title('Traçado de linhas de corrente')`
- [_edit_streamlines · L646](../foamstudio/analysis_views.py#L646) — `ttk.Checkbutton(panel, text='Setas indicando o fluxo', variable=arrow)`
- [_edit_streamlines · L647](../foamstudio/analysis_views.py#L647) — `ttk.Checkbutton(panel, text='Cor da linha por velocidade no plano XY', variable=color)`
- [_edit_streamlines · L648](../foamstudio/analysis_views.py#L648) — `ttk.Checkbutton(panel, text='Mostrar campo de fundo', variable=background)`
- [_edit_streamlines · L650](../foamstudio/analysis_views.py#L650) — `ttk.Checkbutton(panel, text='Continuar nas faces periódicas do caso', variable=periodic, state='normal' if self.periodic_planes else 'disabled')`
- [_edit_streamlines · L681](../foamstudio/analysis_views.py#L681) — `ttk.Button(panel, text='Posicionar na vista', command=lambda: apply(True))`
- [_edit_streamlines · L682](../foamstudio/analysis_views.py#L682) — `ttk.Button(panel, text='Aplicar', style='Accent.TButton', command=lambda: apply(False))`

## result_png.py

- [export_png · L119](../foamstudio/result_png.py#L119) — `filedialog.asksaveasfilename(parent=view, title='Exportar imagem dos resultados', defaultextension='.png', filetypes=[('Imagem PNG', '*.png')], initialfile='resultado.png')`
- [export_png · L124](../foamstudio/result_png.py#L124) — `messagebox.showerror('Exportar PNG', str(error), parent=view)`

## result_style.py

- [settings · L205](../foamstudio/result_style.py#L205) — `tk.Toplevel(view)`
- [settings · L207](../foamstudio/result_style.py#L207) — `window.title('Aparência dos resultados')`
- [tab · L216](../foamstudio/result_style.py#L216) — `book.add(frame, text=name)`
- [field · L225](../foamstudio/result_style.py#L225) — `ttk.Checkbutton(frame, text=label, variable=values[name])`
- [field · L236](../foamstudio/result_style.py#L236) — `tk.Button(frame, textvariable=var, command=choose, bg=initial or '#ddd', width=13)`
- [field · L238](../foamstudio/result_style.py#L238) — `ttk.Button(frame, text='Usar tema', command=lambda: (var.set(''), widget.configure(bg='#ddd')))`
- [apply · L317](../foamstudio/result_style.py#L317) — `messagebox.showerror('Aparência', 'Confira os intervalos. Informe mínimo e máximo em ordem crescente ou deixe ambos vazios.', parent=window)`
- [settings · L342](../foamstudio/result_style.py#L342) — `ttk.Button(actions, text='Padrão', command=preset)`
- [settings · L343](../foamstudio/result_style.py#L343) — `ttk.Button(actions, text='Aplicar', command=apply)`
- [settings · L344](../foamstudio/result_style.py#L344) — `ttk.Button(actions, text='Cancelar', command=window.destroy)`

## windows_setup.py

- [__init__ · L242](../foamstudio/windows_setup.py#L242) — `root.title('Instalar FoamLSN')`
- [__init__ · L270](../foamstudio/windows_setup.py#L270) — `ttk.Button(form, text='Detectar WSL', command=self.detect)`
- [__init__ · L279](../foamstudio/windows_setup.py#L279) — `ttk.Button(form, text='Procurar…', command=browse)`
- [__init__ · L286](../foamstudio/windows_setup.py#L286) — `ttk.Checkbutton(form, text='Criar atalho na área de trabalho', variable=self.desktop)`
- [__init__ · L290](../foamstudio/windows_setup.py#L290) — `ttk.Button(form, text='Instalar', command=self.start)`
- [browse_folder · L297](../foamstudio/windows_setup.py#L297) — `filedialog.askdirectory(parent=self.root)`
- [browse_wsl · L302](../foamstudio/windows_setup.py#L302) — `filedialog.askopenfilename(parent=self.root, filetypes=[('Executável do WSL', 'wsl.exe')])`
- [browse_foam · L308](../foamstudio/windows_setup.py#L308) — `filedialog.askopenfilename(parent=self.root, filetypes=[('OpenFOAM bashrc', 'bashrc')])`
- [start · L361](../foamstudio/windows_setup.py#L361) — `messagebox.showerror('Instalar FoamLSN', 'Escolha uma pasta absoluta em um disco local.', parent=self.root)`
- [poll · L394](../foamstudio/windows_setup.py#L394) — `messagebox.showerror('Instalar FoamLSN', data[-1700:], parent=self.root)`
- [poll · L396](../foamstudio/windows_setup.py#L396) — `messagebox.askyesno('Instalação concluída', 'Abrir o FoamLSN agora?', parent=self.root)`
