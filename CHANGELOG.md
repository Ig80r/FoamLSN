# Histórico de mudanças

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
