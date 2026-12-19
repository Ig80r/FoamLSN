# FoamLSN · edição Qt para comparação

A interface PySide6 roda em paralelo à interface Tkinter. Cada processo possui seu próprio controlador. Ambos usam o mesmo formato de projeto. Para comparar alterações, abra cópias diferentes do mesmo caso ou use diretórios de trabalho separados. Gravar o mesmo arquivo nas duas janelas pode sobrescrever alterações.

## Iniciar

No Windows desta estação, abra **Abrir-FoamLSN-Qt.cmd**. O atalho tradicional **Abrir-FoamLSN.cmd** continua disponível. O atalho Qt pode reutilizar o Python privado do FoamLSN quando as bibliotecas Qt estiverem em `build/qt-deps`.

Em outra instalação use Python 3.12 ou superior com um ambiente virtual. A edição Qt dispensa Tcl e Tk. No Linux, use uma sessão gráfica com suporte a Qt. Na raiz do projeto execute

```sh
python -m pip install -e ".[qt]"
python main_qt.py
```

Opções aceitas pelo lançador Qt incluem `--workspace`, `--foam-version`, `--bashrc`, `--distro`, `--wsl-executable` e `--gpu-bashrc`. O comando original `python -m foamstudio` mantém a interface anterior e a CLI.

## Correspondência com a interface anterior

| Área do aplicativo | Apresentação Qt | Fonte de comportamento |
|---|---|---|
| Início, modos CFD e CFD–DEM, projeto, console, estado, temas | shell.py, theme.qss | Studio, preferências e histórico do projeto |
| Arquivo, Editar, Scripts, Exibir e Ajuda | bridge.py | Menus e callbacks de Studio, incluindo ZIP, CAD, Python, diagnóstico e ParaView |
| Geometria, dimensões, obstáculos e refinamentos | geometry.py e forms.py | Studio._input, edição de sólidos e regiões, histórico |
| Montagem por formas, Caneta, Domínio, Operações, condições, GEO/MSH/STL | geometry.py, dialogs.py e viewport.py | AssemblyEditor, PathDraft, Studio e exportadores |
| Vistas, seleção, manipulação, pan, zoom e enquadramento | viewport.py | Viewport, BoundaryView, VolumeView e câmera original |
| Malha, refinamentos, métricas, cortes e pasta | stages.py e forms.py | Studio, malha e relatório originais |
| Física, fluidos, reologia, fronteiras, gravidade, inserção e scripts DEM | stages.py, dialogs.py, forms.py | SectionTabs, GravityPanel, ParticleEditor e fluid_tools |
| Solver, regime, modelos e custo, resíduos, parada e cancelamento | stages.py, jobs.py | Studio._start e _poll, SolverHistory e backend original |
| Resultados, reprodução, traçado, vetores, aparência, PNG, resumo, exportadores | stages.py, forms.py, viewport.py | FieldViewer, análise de campos, result_style e result_png |
| Ensaios e histórico de partículas | bridge.py, stages.py, dialogs.py | CfdemPanel e callbacks de Studio |

## Limites da transição

O lançador seleciona a apresentação em `foamstudio/frontend.py` antes de carregar os controladores. A edição Qt usa apenas o ciclo de eventos do QApplication. As declarações dos formulários e as validações ainda são compartilhadas com Studio. O modelo Python em `model.py` e `widgets.py` preserva a convenção de callbacks e opções da interface antiga. Os controles visíveis são Qt. Temporizadores usam QTimer, diálogos usam QDialog e os desenhos em `scene.py` são apresentados via QPainter e QImage. No Windows, o renderizador WGL pode usar uma superfície QWindow e transferir o quadro para o Qt.

Use processos separados para a comparação. Leituras síncronas e a cópia de quadros podem afetar a responsividade em cenas grandes. A camada Qt usa QThread para os trabalhos assíncronos, mantém a fila de logs e os eventos de parada. Os instaladores distribuídos anteriormente não incluem o frontend Qt.

## Visualização e acompanhamento

Em **Exibir**, escolha o tema da interface e o fundo da visualização separadamente. O botão no cabeçalho alterna entre o tema claro suave e o escuro. O seletor e o rodapé identificam o modo CFD ou CFD-DEM.

Expanda o console para consultar o log com horários, as últimas 300 iterações ou instantes de resíduos e os dicionários disponíveis do caso. O registro completo do Gmsh fica em `gmsh.log` na pasta da execução.

Na malha Gmsh 2D, informe os tamanhos em metros. Nos casos periódicos com recortes, o gerador recupera os arcos de círculos e limita localmente o tamanho dos elementos junto a eles quando o refino dos obstáculos está ativo. Gere a malha novamente para aplicar essa mudança a projetos existentes. Confira a qualidade antes de executar o solver.

## Verificação

`python tests/test_qt.py --exercise` bloqueia importações de `tkinter` e `_tkinter`, usa um diretório temporário, percorre as etapas, abre diálogos, testa a Caneta, edição, desfazer e a execução de um script. Defina `FOAMLSN_TEST_QT_SOLVER=1` para também gerar malha, executar cinco iterações no OpenFOAM v2606, abrir campos, exportar PNG e solicitar o cancelamento de outra geração. A execução curta verifica integração. A convergência física não é critério desse teste.

A validação completa ainda requer comparação manual dos gestos e atalhos, de monitores com escalas diferentes, CAD 3D, perfis e casos CFD–DEM, simulações longas, encadeamento de todos os diálogos, ParaView e formatos de exportação.
