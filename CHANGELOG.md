# Histórico de mudanças

## 0.22.6 - 2026-12-18

- Melhor desempenho ao visualizar e editar muitos obstáculos e geometrias periódicas.
- Indicador de carregamento para projetos, malhas, campos e trajetórias.
- Vetores com amostragem, densidade, comprimento e cores configuráveis por velocidade ou pressão.
- Linhas de corrente com continuidade periódica e exportação PNG com controle de fundo e barra de cores.

## 0.22.5 - 2026-12-17

- Publica instaladores atualizados para Windows x64 e Linux x86_64 (`.deb` e `.run`).
- Inclui a continuidade dos obstáculos nas fronteiras periódicas e os projetos de exemplo.
- Adiciona o exemplo de meio poroso com círculos nativos editáveis, sem duplicar os grãos físicos.
- Corrige a importação de scripts Python quando o aplicativo usa seu runtime privado.
- Registra o commit de origem também no pacote Windows e valida suas bibliotecas com o Python incluído.
- Mantém as limitações documentadas de O-grid e montagem CAD 3D para obstáculos que atravessam fronteiras.

## Continuidade de obstáculos em fronteiras periódicas - 2026-12-17

- Mostra a parte do obstáculo que atravessa o limite no lado periódico parceiro, incluindo os cantos.
- Permite selecionar e arrastar qualquer parte sem duplicar o objeto salvo; preserva edição e desfazer.
- Recorta o fluido no Gmsh 2D e mantém os nomes das paredes e as restrições dos pares periódicos.
- Ajusta a amostragem das curvas nos cortes para evitar arestas pequenas artificiais e preserva o refino local.
- Sincroniza as células de borda em cortes cartesianos 2D/3D e inclui imagens na preparação snappy.
- Preserva os obstáculos periódicos na montagem por formas 2D e aceita aberturas parciais conformes no preparo CFD–DEM.
- Inclui um projeto de exemplo; O-grid e montagem CAD 3D mantêm suas limitações documentadas.

## Instaladores Linux 0.22.4 - 2026-12-17

- Adiciona instaladores `.deb` e `.run` para Linux x86_64, testados no Ubuntu 24.04.
- Inclui atalhos no menu, comandos de terminal e bibliotecas nativas de renderização já compiladas.
- Mantém projetos e preferências fora da instalação; permite escolher a pasta por `--workspace` ou `FOAMLSN_WORKSPACE`.
- Preserva dados do usuário ao atualizar e desinstalar; verifica a integridade do conteúdo do `.run`.
- Disponibiliza assistentes opcionais para OpenFOAM v2606 e o perfil CFDEM Foundation 6.
- Publica checksums SHA-256 e registra o commit de origem nos pacotes.

## Leitura MPI direta e ajustes de Física - 2026-12-16

- Adiciona Resultados MPI → Sem juntar: o solver preserva processorN e não executa reconstructPar.
- Lê os campos sob demanda na malha original usando cellProcAddressing, em CFD e CFD–DEM 2D/3D.
- Aplica a leitura direta à animação, campos, linhas de corrente e exportações CSV/VTK/EnSight.
- Mostra somente modelos compatíveis e adiciona ajuda por modelo com botões ? e (?).
- Corrige a atualização imediata de Física ao trocar CFD–DEM por CFD e respeita o modo escolhido ao carregar o projeto.
- Oculta em 2D os seletores Raio X e de face; mantém a atribuição clicando nas fronteiras.
- Retira temporariamente os controles de adaptação transiente da interface, preservando os resultados antigos.

## Catálogo de escoamento e LES - 2026-12-16

- Inclui todos os 34 modelos da biblioteca incompressível v2606, com RANS, transição, tensões de Reynolds, SAS, DES e LES.
- Ordena por custo típico do caso e acrescenta catálogo pesquisável com família, custo e compatibilidade visíveis.
- Prepara campos escalares e tensoriais, condições de parede, equações auxiliares, filtros e deltas específicos de cada fechamento.
- Usa discretização espacial e temporal apropriada à resolução de escalas em LES/DES/SAS.
- Exige 3D transiente para modelos que resolvem escalas e seleciona o regime automaticamente na interface.
- Preserva os projetos existentes, registra resíduos adicionais e mostra novos campos escalares em Resultados.
- Distingue v2512, v2606 e o perfil Foundation 6 do CFDEM; inclui v2f somente no perfil compatível.

## Malhas e regiões de refinamento 2D - 2026-12-16

- Expõe oito opções 2D, incluindo presets triangular, quadrangular dominante e BAMG.
- Separa o refino das paredes externas do refino dos obstáculos, com tamanho e faixa próprios.
- Adiciona regiões vermelhas retangulares, circulares e elípticas na geometria, com movimento, dimensão, rotação pelo mouse e desfazer.
- Aplica regiões ao tamanho de células do fluido sem gerar obstáculos ou novas fronteiras.
- Permite regerar malhas importadas pelos contornos, preservando furos, grupos físicos e pares periódicos compatíveis.
- Corrige células de transição do refino cartesiano antes do checkMesh e adapta a visualização e a adaptação transiente à topologia resultante.
- Coloca os formulários de geometria e malha em painéis roláveis.

## Gravidade configurável - 2026-12-16

- Adiciona Física → Gravidade: ativação, seis sentidos dos eixos e intensidade em m/s².
- Compartilha o vetor entre o peso DEM e o empuxo CFD–DEM, inclusive nos cilindros 2D e no tutorial.
- Adiciona aceleração uniforme real ao CFD isolado, com condições de pressão compatíveis.
- Salva a gravidade no projeto, preserva os padrões de projetos antigos e mantém a malha aprovada ao alterar o campo.
- Restringe gravidade em Z a projetos 3D e usa a intensidade configurada nas estimativas de passo DEM.

## Organização e responsividade da interface - 2026-12-16

- Separa Física em Fluido, Fronteiras e Partículas, com seletores uniformes e destaque da seção ativa.
- Organiza a inserção em quantidade, localização, programação e movimento; mostra apenas os campos aplicáveis.
- Separa X/Y/Z, mantém Aplicar e importação Python acessíveis e adapta formulário/prévia ao espaço disponível.
- Padroniza os seletores de páginas do tutorial CFD–DEM e da montagem; melhora o contraste das abas restantes.
- Evita rótulos cortados no Solver e permite ajustar a largura do formulário em relação aos gráficos.
- Usa “partículas” em todos os controles e reaproveita a nuvem durante o arraste para reduzir o trabalho por movimento.

## Inserção DEM e prévia em Física - 2026-12-16

- Corrige a inicialização de paredes STL dos cilindros 2D, ampliando o período artificial em Z usado pelo DEM.
- Adiciona partículas e região de inserção em Física, com arraste da região ou de uma partícula nos planos XY/XZ/YZ.
- Inclui linha, nuvem com semente, quantidade total, velocidade inicial, taxa em partículas/s e lotes a cada N passos DEM.
- Importa agendas Python com passo ou tempo por partícula; salva os eventos no projeto.
- Executa eventos dentro das trocas CFD–DEM; verifica o local ocupado, incluindo imagens periódicas, e registra inserções omitidas.

## 0.22.4 - 2026-12-16

- Exporta todos os quadros DEM sem depender dos tempos reconstruídos ou do cache do visualizador.
- Lê o dump em sequência para não carregar todo o histórico de partículas na memória.
- Usa a série MPI do fluido quando a reconstrução contém apenas o último quadro ou uma amostra.
- Inicia a animação no primeiro quadro e respeita o último passo CFD concluído na parada.

## 0.22.3 - 2026-12-16

- Corrige a abertura de partículas pelo ParaView --script quando a interface não define __file__.
- Mantém a localização relativa ao script quando __file__ está disponível e usa o caminho do caso exportado como alternativa.

## 0.22.2 - 2026-12-16

- Exporta as partículas ao concluir CFD–DEM e abre no ParaView uma cena com raios físicos, cilindros 2D, IDs e domínio transparente.
- Mantém quadros vazios na série DEM para que partículas que saíram do domínio não permaneçam desenhadas.
- Adiciona Parar simulação e salvar, separado de Cancelar, com gravação do estado e reconstrução MPI dos resultados parciais.
- Permite parada em CFD e CFD–DEM, incluindo transientes com malha adaptativa e reconstrução por amostragem.
- Identifica resultados parciais e informa o instante e as trocas efetivamente concluídas.

## 0.22.1 - 2026-12-15

- Corrige a compilação dos cilindros 2D (opções Make e ordem do solver phiIB).
- Sincroniza periodicidade CFD e DEM nos eixos da caixa, incluindo campos cyclic, paredes, inserção, imagens e torque.
- Corrige o mapeamento de fração volumétrica junto às faces periódicas e partições MPI.
- Normaliza as posições periódicas exibidas e exportadas sem alterar IDs e velocidades.
- Detecta o perfil instalado no WSL, preserva o perfil manual e melhora os erros do instalador.
- Corrige dependências e etapas de compilação em instalações limpas do Ubuntu 24.04.

## 0.22.0 - 2026-12-15

- Fluxo CFD–DEM integrado às etapas de geometria, malha, física, solver e resultados.
- Partículas múltiplas, posições por coordenadas ou scripts Python e saídas DEM configuráveis.
- Fronteira imersa para esferas em 3D e cilindros em 2D.
- Visualização de partículas e exportação da série temporal para o ParaView.
- Reconstrução de todos os resultados, do último tempo ou de uma amostra.
- Instalação do perfil OpenFOAM Foundation 6, CFDEM e LIGGGHTS no Ubuntu do WSL, com reaproveitamento do perfil existente.

## 0.21.0 — 2026-12-14

- Identidade FoamLSN com logo, ícone e paleta verde e laranja.
- Rotação 2D e redimensionamento por eixo com alças no próprio objeto.
- Histórico de geometria com Ctrl+Z no editor e na montagem.
- Visualização OpenGL acelerada em 2D e 3D, com seleção de células e faces.
- Linhas 3D com teste de profundidade, superfícies sombreadas e controle de arestas.
- Cortes X/Y/Z com cache e cálculo nativo opcional para malhas tetraédricas.
- Importação e exportação de geometria/malha para Gmsh e STL, incluindo Blender.
- Fronteiras periódicas por translação e inspeção dos obstáculos internos.
- Configurações explícitas de triangulação Gmsh 2D e otimização Netgen dos tetraedros 3D.
- Métodos de malha existentes preservados, incluindo compatibilidade com projetos anteriores.
- Inicializador Abrir-FoamLSN.cmd, documentação e testes de geometria, interação e GPU.

Validação: 96 testes aprovados no Windows, incluindo geração Gmsh e renderização
na GPU NVIDIA GT 1030. Instaladores da versão 0.20.7 continuam sendo artefatos
anteriores; esta atualização publica o código-fonte da versão 0.21.0.
