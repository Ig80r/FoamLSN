# FoamLSN

## Ensaio inicial CFD–DEM

O ensaio usa o tutorial oficial `settlingTestMPI` do CFDEMcoupling-PUBLIC. A versão
de referência é o commit `abedb0712debed5c055be5aa7262fef62fcf3a62` do
[CFDEMcoupling-PUBLIC](https://github.com/CFDEMproject/CFDEMcoupling-PUBLIC).
O caso tem uma partícula, 320 células e dois processos MPI. O padrão usa cinco
trocas em 0,005 s simulados, equivalentes a 500 passos DEM, e grava apenas o CFD final.

Use um script de ambiente Linux que ative o OpenFOAM Foundation 6 e o
CFDEMcoupling-PUBLIC já compilado com LIGGGHTS. Passe o caminho Linux absoluto
desse script em `--env` e a distribuição em `--distro` no Windows.

```powershell
python -m foamstudio --distro Ubuntu cfdem-probe --env /caminho/cfdem-env.sh
python -m foamstudio cfdem-prepare .\CFDEMcoupling-PUBLIC\tutorials\cfdemSolverPiso\settlingTestMPI .\workspace\cfdem-curto
python -m foamstudio --distro Ubuntu cfdem-smoke .\workspace\cfdem-curto --env /caminho/cfdem-env.sh
```

O preparo funciona sem OpenFOAM e preserva o tutorial original. A execução
tem limite de 60 segundos, ajustável em `--timeout`. Use uma nova pasta para repetir
um ensaio que já iniciou a geração da malha. Os arquivos `cfdem.log` e
`checkMesh.log` registram a execução. `cfdem-result.json` só é produzido se os
campos CFD e a velocidade da partícula estiverem disponíveis no tempo final.

![FoamLSN](foamstudio/assets/logo.svg)

Interface desktop para preparar, simular e analisar casos CFD com OpenFOAM.

Versão atual do código: **0.22.6**. Veja o [histórico de mudanças](CHANGELOG.md).
O projeto foi importado da versão 0.20.7, distribuída como FoamStudio.

## Instalação no Linux

Baixe os instaladores em [Releases](https://github.com/Ig80r/FoamLSN/releases/tag/v0.22.6).
Os pacotes são para **Linux x86_64**, com **glibc 2.39+**, **Python 3.12+** e
**Tkinter**. Foram testados no Ubuntu 24.04. O programa funciona nativamente,
sem WSL; abrir a interface requer uma sessão gráfica.

### Instalação completa no Ubuntu 24.04 x86_64

Baixe [FoamLSN-0.22.6-Linux-Completo.sh](https://github.com/Ig80r/FoamLSN/releases/download/v0.22.6/FoamLSN-0.22.6-Linux-Completo.sh) e execute na pasta do download, como usuário normal, com internet e acesso a sudo.

```bash
bash FoamLSN-0.22.6-Linux-Completo.sh
```

O script instala o FoamLSN se ausente, as dependências, o Gmsh e o OpenFOAM v2606 para CFD. Para CFD–DEM, compila os componentes necessários do OpenFOAM Foundation 6, LIGGGHTS e CFDEM em um perfil separado. Reutiliza instalações compatíveis. A compilação pode levar horas. Use `--check` para verificar sem instalar. O log da compilação fica em `~/.local/share/foamlsn/cfdem-6/install.log`.

### Instalação somente do aplicativo

No Ubuntu/Debian compatível, instale o pacote `.deb` pelo terminal na pasta do download:

```sh
sudo apt install ./FoamLSN-0.22.6-Linux-amd64.deb
foamlsn
```

O apt instala as dependências Python/Tkinter. O aplicativo aparece no menu como
**FoamLSN** e fica em `/opt/foamlsn`. Para remover: `sudo apt remove foamlsn`.

Como alternativa, o instalador `.run` instala somente para o usuário atual:

```sh
sh FoamLSN-0.22.6-Linux-x86_64.run --install-deps
~/.local/bin/foamlsn
```

Execute o `.run` sem sudo. `--install-deps` usa sudo apenas para instalar as
dependências pelo apt; omita a opção se Python/Tkinter já estiverem disponíveis.
O destino padrão é `~/.local/share/foamlsn/app`, com atalhos no menu e comandos
em `~/.local/bin`. Use `--help` para personalizar os diretórios. Para atualizar,
execute o novo `.run`; para remover, execute `~/.local/bin/foamlsn-uninstall`.

Os projetos e preferências ficam em `${XDG_DATA_HOME:-~/.local/share}/foamlsn/workspace`,
fora do programa. A atualização e a desinstalação preservam esses dados. Para usar
outra pasta, execute `foamlsn --workspace /caminho/projetos` ou defina
`FOAMLSN_WORKSPACE`. Um interpretador alternativo pode ser escolhido com `FOAMLSN_PYTHON`.

Os instaladores incluem os renderizadores nativos de CPU já compilados.
**OpenFOAM e CFDEM são instalados separadamente**: use os ambientes existentes
ou os assistentes opcionais `foamlsn-install-openfoam` (v2606) e
`foamlsn-install-cfdem` (Foundation 6 + LIGGGHTS/CFDEM). Esses assistentes baixam
dependências e podem solicitar sudo; o CFDEM também precisa ser compilado.
No `.run`, `--with-openfoam` e `--with-cfdem` acionam os mesmos assistentes.

Para conferir os downloads, mantenha os três arquivos na mesma pasta e execute:

```sh
sha256sum -c FoamLSN-0.22.6-Linux-SHA256SUMS.txt
```

### Gerar os instaladores

Em Ubuntu 24.04 x86_64, com Python 3.12+, gcc e dpkg-deb (`build-essential` e
`dpkg-dev`), execute na raiz do clone:

```sh
python3 packaging/build_linux.py dist/linux --source-commit "$(git rev-parse HEAD)"
```

O comando gera `.deb`, `.run` e SHA-256, compila as bibliotecas nativas e registra
o commit em `BUILDINFO.json`. Escolha uma pasta de saída sem instaladores anteriores.


## Logo, rotação e intercâmbio de geometria

A identidade FoamLSN usa a paleta verde e laranja existente. A logo vetorial está em
`foamstudio/assets/logo.svg`; o cabeçalho e o ícone da janela usam o mesmo símbolo.
Os arquivos de imagem acompanham a instalação. Para regenerá-los, execute
`python packaging/build_brand_assets.py` em um ambiente com Pillow.

No Windows, abra **Abrir-FoamLSN.cmd** para executar o código deste clone.
O atalho procura o Python do `.venv`, o runtime do FoamStudio instalado e então
o `pythonw.exe` do PATH. A instalação antiga do programa continua independente.

### Objetos 2D

Em **Montar com formas**, selecione um objeto e informe **Rotação (°)**, ou use
os botões −15°, +15° e +90°. A alça circular ↻ também gira o objeto pelo mouse;
Shift limita a rotação a incrementos de 15°. A alça quadrada ajusta o tamanho.
No editor principal, **Editar → Girar objeto 2D** (Ctrl+R) aplica um incremento
à seleção. A rotação é anti-horária em torno do centro e fica salva no projeto;
elipses, polígonos, fronteiras e a malha usam a mesma transformação.

Abra `examples/objetos-rotacionados.foamstudio.json` para experimentar.

### Obstáculos atravessando fronteiras periódicas

Em **Física → Fronteiras**, escolha **Periódica** no par de lados desejado.
Depois, em **Geometria**, arraste o obstáculo até atravessar esse limite: a parte
que sai aparece no lado parceiro. Nos cantos, a continuação considera os dois
eixos periódicos. Arrastar qualquer uma das partes move o mesmo objeto; editar,
salvar e desfazer continuam trabalhando com um único obstáculo.

Os recortes são usados também na malha, mantendo as paredes do obstáculo e as
aberturas periódicas correspondentes. Funciona no Gmsh 2D, inclusive em contornos
desenhados com pares por translação, na montagem por formas 2D e em caixas
cartesianas 2D/3D. O-grid exige o obstáculo inteiro no interior: para atravessar
um limite, escolha Gmsh ou uma opção cartesiana. A montagem CAD 3D ainda não faz
essa repetição automática.

Abra [obstaculo-periodico.foamstudio.json](examples/obstaculo-periodico.foamstudio.json)
para experimentar com entrada/saída em X e periodicidade em Y. As fronteiras
não periódicas continuam limitando a posição do obstáculo.

### Montagem e visualização 3D

O primeiro volume de fluido do tipo caixa usa as dimensões do projeto. As outras
primitivas começam com proporções ajustadas ao domínio. Selecione uma forma para
editar centro e dimensões. Use **Mover em: Vista / XY / XZ / YZ** para escolher o
plano de arraste; Shift + arrastar mantém o movimento em Z. Um plano visto de
perfil não permite arraste: mude a vista ou use os campos numéricos.

**Ver através do domínio** mostra a caixa de fluido em aramado para inspecionar
os obstáculos. Os modos **Sombreado**, **Com arestas** e **Aramado** controlam a
prévia. As vistas Iso/XY/XZ/YZ, os eixos coloridos e Enquadrar ajudam na orientação.
O visualizador de malhas e resultados aproveita melhor a área disponível e tem
sombreamento também quando o renderizador nativo não está presente.

Abra `examples/montagem-3d.foamstudio.json` para experimentar.

### Gmsh e Blender

Em **Arquivo → Exportar geometria / malha**, ou no botão da aba Geometria:

| Saída | Uso |
| --- | --- |
| GEO | Geometria nativa editável no Gmsh, com grupos físicos |
| MSH | Malha 2D ou volumétrica 3D gerada pelo Gmsh, em MSH 2.2 ASCII |
| STL da geometria | Superfície do domínio fluido após as operações booleanas; em 2D inclui a espessura Z |
| STL da malha gerada | Superfície externa e contornos dos obstáculos da malha CFD atual, triangulados |

GEO não exige executar o Gmsh. Gerar MSH ou STL da geometria exige selecionar
`gmsh.exe`; exportar o STL de uma malha já gerada não exige Gmsh ou OpenFOAM.
Para exportar uma geometria externa importada, gere sua malha e selecione a saída
STL da malha gerada. As operações rodam em segundo plano e preservam o destino
anterior se houver falha ou cancelamento.

No Blender, use **Arquivo → Importar → STL**. Os valores exportados estão em
metros; use escala 1 e unidade metro. STL é uma superfície triangulada: não
preserva células volumétricas, curvas CAD, materiais ou condições de contorno.
Use GEO/MSH para manter os grupos físicos no Gmsh.

**Arquivo → Importar Gmsh / CAD / STL** aceita também STL ASCII e binário.
Selecione 3D e a unidade do arquivo. O STL deve ser um único invólucro fechado,
conectado e sem arestas não manifold; ele delimita o volume de fluido, e não um
obstáculo a inserir em um domínio existente. A orientação das faces é corrigida
antes de remalhar. Buracos, duplicatas e invólucros desconectados são rejeitados
com uma mensagem específica. Para múltiplos volumes ou cavidades isoladas, use
STEP ou GEO. Autointerseções e qualidade geométrica ainda dependem da validação
no Gmsh e do `checkMesh`. Atribua os grupos de entrada e saída na aba Física.

Para rodar os testes de intercâmbio com o Gmsh instalado:

```powershell
$env:FOAMSTUDIO_GMSH = 'C:\caminho\gmsh.exe'
python -m unittest discover -s tests -v
```


## Fluidez, alças de dimensão e condições periódicas

Selecione um objeto e arraste as alças **X** e **Y** para alterar somente aquela
dimensão, mantendo o centro. As alças acompanham a rotação do objeto. Em 3D há
também uma alça Z. O quadrado no canto continua redimensionando proporcionalmente.
Ao alongar só um eixo, círculos viram elipses e esferas viram elipsoides.
Cilindros e cones mantêm seção circular: suas alças X/Y ajustam o raio.

No Windows, as vistas 2D e 3D ativam **OpenGL na GPU** automaticamente quando conseguem
criar um contexto acelerado. Se o contexto estiver indisponível, usam a visualização por CPU.
Com OpenGL, a geometria fica armazenada no contexto gráfico;
girar, mover e ampliar a câmera não reconstrói a malha nem copia um bitmap da
CPU a cada quadro. A seleção de faces por cor/ID e as alças de edição continuam
funcionando no mesmo painel. **Ajuda → Diagnóstico da visualização** mostra
o fabricante, a placa e a versão OpenGL efetivamente usados.

Quando ativada, a visualização OpenGL em 2D atende à prévia, à montagem, às fronteiras
físicas, às arestas das malhas geradas e aos campos de resultados. A triangulação para desenhar
os campos preserva células côncavas e os IDs de células usados para consultar
valores. A aceleração não altera o gerador de malha: Gmsh, O-grid, refino local,
Snappy 2D, uniforme e graduada continuam disponíveis conforme o projeto.

No 3D, as linhas do domínio e dos cortes respeitam a profundidade dos obstáculos;
as alças de edição continuam visíveis como controles sobrepostos. A superfície
da malha começa sombreada; marque **Arestas** para mostrar a grade. Os cortes
X/Y/Z guardam até quatro posições recentes e, com OpenGL, enviam suas arestas em lote à GPU,
sem criar milhares de linhas Tkinter a cada movimento da câmera. Os cortes de
malhas tetraédricas têm cálculo nativo em C quando o componente está disponível;
malhas poliédricas continuam usando o cálculo geral, incluindo regiões côncavas.
A posição do corte é aplicada ao soltar a barra; a coordenada acompanha o arraste.

A visualização por CPU usa o renderizador C do projeto, compilado localmente quando necessário se
há GCC/Clang no PATH. A alternativa em Tkinter limita os triângulos desenhados
e identifica a prévia simplificada. Para diagnóstico, defina a variável de
ambiente `FOAMLSN_RENDERER=cpu` antes de iniciar o programa. Essa escolha controla
a visualização; o perfil GPU do solver é configurado separadamente.

Vistas ocultas não são redesenhadas, arrastes são agrupados e as superfícies
guardam somente os vértices usados no desenho. A cadência de atualização inclui
o tempo de renderização, evitando acrescentar outro intervalo inteiro após
cada quadro.

### Desfazer geometria

Use **Ctrl+Z** ou **Editar → Desfazer geometria** no editor principal. Na montagem,
há também o botão **Desfazer**. O histórico inclui adição, remoção, duplicação,
rotação, dimensões, movimento, funções das formas, alterações de contornos e
pares de fronteiras. Um arraste completo equivale a uma ação, mesmo com muitos
eventos de mouse. Edições numéricas são agrupadas enquanto o campo está em foco.

O histórico mantém até 60 ações na sessão e reinicia ao abrir outro projeto.
Na ferramenta de desenho, Ctrl+Z continua desfazendo os passos do contorno;
os campos físicos de escoamento são preservados ao desfazer a geometria.

### Qualidade da malha 3D

A geração de tetraedros do CAD executa a otimização Netgen do Gmsh antes da
conversão para OpenFOAM (`Mesh.OptimizeNetgen = 1`). Isso melhora a forma e a
conectividade local dos tetraedros. A mensagem de qualidade do Gmsh e os critérios
de volumes finitos do OpenFOAM medem propriedades diferentes: o `checkMesh`
continua sendo executado com todas as verificações e seus limites originais.

Se a geração com uma versão de Gmsh sem suporte a Netgen falhar, use uma versão
com esse otimizador. A otimização pode aumentar o tempo de geração; ela roda
no processo de trabalho, mantendo a interface disponível.

Na aba **Física** em 3D, use **Raio X** para ver os obstáculos internos com o contorno
do domínio em aramado. **Todos os contornos** mostra a superfície externa;
**Só obstáculos** isola os obstáculos reconhecidos. A lista de patches e
**Face selecionada** permitem acessar contornos ocultos. Use **Configurar face /
grupo Gmsh** para editar a condição sem depender do clique na vista.

Para condições periódicas no CAD/Gmsh:

1. Gere a malha uma vez para identificar os nomes das faces/grupos.
2. Em **Física → Periodicidade**, escolha duas fronteiras planas que coincidam
   por translação, com normais opostas. Isso também funciona em contornos 2D
   desenhados, sem depender dos antigos botões X/Y.
3. Aplique o par, salve e gere novamente a malha. O Gmsh recebe restrições
   periódicas de superfície/curva, e a conversão verifica os vértices de cada
   face antes de escrever os patches `cyclic` do OpenFOAM.
4. Para remover um par de CAD, atribua Parede ou outra condição a uma das faces
   em **Configurar face / grupo Gmsh**; a parceira também deixa de ser periódica.

A periodicidade implementada é **conforme e por translação**. Um MSH já pronto
precisa conter a mesma discretização nas duas fronteiras. Se não houver
correspondência, gere-o no Gmsh com restrições periódicas e importe novamente.
Para CAD importado, o projeto guarda as entidades dos grupos para aplicar as
restrições ao remalhar; projetos importados mais antigos podem precisar de nova
importação para obter esses metadados. Periodicidade rotacional e `cyclicAMI`
não fazem parte deste fluxo. O solver atual ainda exige entrada e saída; um
canal totalmente periódico requer também definir a força ou o gradiente de
pressão que sustenta o escoamento.

Reabra o programa pelo **Abrir-FoamLSN.cmd** depois de atualizar o código, para
carregar as alterações e o renderizador nativo.

## Trabalhar em mais de uma estação

Clone o repositório uma vez por estação. Substitua `SEU_USUARIO` pelo proprietário do repositório no GitHub. Para enviar alterações, autentique o Git com uma conta com acesso de escrita.

```powershell
git clone https://github.com/SEU_USUARIO/FoamLSN.git
Set-Location FoamLSN
python -m venv .venv
.\.venv\Scripts\python.exe -m foamstudio
```

Antes de editar, atualize o clone. Ao terminar, adicione os arquivos alterados e envie o commit. Rode `git pull --ff-only` na outra estação para receber as alterações.

```powershell
git pull --ff-only
git status
git add -- foamstudio
git commit -m "Descreva o que mudou"
git push
```

Ajuste os caminhos de `git add` aos arquivos que editou. Abra o programa a partir do clone para rodar o código atualizado. Para atualizar uma instalação empacotada, gere um novo instalador com os passos abaixo. Ambientes virtuais, preferências, casos locais, resultados e binários ficam fora do Git.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

### Instalador para Windows

Abra **FoamLSN-0.22.6-Setup-Windows-x64.exe** e selecione a distribuição WSL que já usa. Para atualizar, selecione a pasta da instalação existente. Mantenha `auto` no campo **OpenFOAM (arquivo bashrc)** para detectar o ambiente de CFD. Para uma instalação personalizada, informe o caminho Linux até o `etc/bashrc`.

Deixe **Instalar OpenFOAM e CFD–DEM** selecionado. O instalador reutiliza a distribuição e o perfil CFD–DEM existente, quando encontrados. Em uma instalação nova, ele baixa e compila OpenFOAM Foundation 6, CFDEMcoupling e LIGGGHTS em `~/.local/share/foamlsn/cfdem-6` e registra o perfil no aplicativo. A compilação exige internet e pode demorar. O terminal do Ubuntu pode solicitar a senha do `sudo`. O log da compilação fica em `~/.local/share/foamlsn/cfdem-6/install.log`. A desinstalação pelo Windows preserva os projetos e o WSL.

Para compilar o instalador, gere primeiro o pacote portátil e rode `python packaging/build_setup.py workspace/FoamStudio-Windows-x64 workspace/FoamStudio-Setup-Windows-x64.exe`.

### Fluido e resolução

Nos transientes turbulentos (URANS, SAS, DES e LES), o **Courant alvo** padrão é 0,5. O PIMPLE ajusta o passo interno e grava por tempo físico. Assim, **Passo de tempo** limita o passo interno e também determina o intervalo de gravação. **Intervalos de saída × Passo de tempo** define o tempo final. Use Courant alvo igual a zero para rodar com passo fixo. A malha adaptativa laminar conserva o cálculo com passo fixo.

Com mais de um núcleo, **Solver → Resultados MPI** oferece **Sem juntar · leitura direta MPI**, **Juntar todos os tempos**, **Juntar uma amostra** e **Juntar somente o último**. Em **Sem juntar**, o solver mantém os campos nas pastas `processorN` e não executa `reconstructPar`. A aba **Resultados** abre todos os instantes completos diretamente, incluindo animação, campos e linhas de corrente, sobre a malha original. O mapa `cellProcAddressing` posiciona os valores de cada processo em memória; nenhum campo global é gravado para visualizar. O modo funciona em malhas fixas 2D, Gmsh e 3D, CFD e CFD–DEM. As exportações CSV, VTK e EnSight também usam os dados paralelos. Em **Abrir no ParaView**, o caso permanece disponível como **Decomposed Case**. Nos outros modos, a amostra inclui o último quadro e os arquivos MPI continuam preservados.

Na aba **Solver**, o seletor de gráficos acompanha resíduos iniciais e finais, Courant, continuidade, queda de pressão, vazões e desequilíbrio de vazão. Courant e continuidade vêm do log. A queda de pressão é a diferença das pressões médias ponderadas por área na entrada e na saída, convertida em Pa com a densidade do projeto. A vazão soma o fluxo volumétrico `phi` nos contornos. Nos transientes, pressão e vazão são amostradas nos tempos de gravação. Os resultados antigos mostram as séries disponíveis no log.

Em **Física → Biblioteca de fluidos**, escolha um estado de referência ou informe suas próprias propriedades. O projeto guarda o nome do fluido, a densidade, a temperatura de referência e a viscosidade cinemática. Você pode informar a viscosidade dinâmica em Pa·s e o aplicativo calcula ν = μ/ρ. As propriedades do catálogo são aproximadas. O solver atual calcula escoamento isotérmico incompressível de uma fase, com pressão cinemática. Para gases, use esse modelo quando a variação de densidade for pequena. **Reologia** oferece Newtoniano, lei de potência, Bird–Carreau, Cross, Herschel–Bulkley (Bingham com n = 1) e Casson.

Em **Malha → Sugerir resolução pelo escoamento**, informe um comprimento representativo, como o diâmetro hidráulico do duto ou o diâmetro do obstáculo. A sugestão usa Reynolds e correlações de camada-limite em placa plana como estimativa inicial. Em RANS e na faixa da correlação, o cálculo estima também a distância entre a parede e o centro da primeira célula para um y⁺ alvo. Verifique os resultados com refinamentos sucessivos e confira o y⁺ obtido no caso.

### Importação Gmsh

Em **Arquivo → Importar geometria ou malha Gmsh**, escolha dimensão e unidade. MSH 2.2 ASCII é lido diretamente. Para MSH 4/binário, GEO autossuficiente, STEP, BREP e IGES, selecione o executável Gmsh. O formato 2D aceita triângulos e quadrângulos lineares em um plano paralelo a XY, extrudidos em uma camada. O 3D aceita tetraedros, hexaedros, prismas e pirâmides lineares. A geometria importada pode ser remalhada. O MSH importado mantém a discretização original.

O projeto leva o arquivo importado internamente. Em **Física → Configurar grupos Gmsh**, atribua entrada, saída, parede ou deslizamento. O controle preserva os nomes dos grupos de contorno, com caracteres compatíveis com OpenFOAM. Grupos de volumes são tratados como um domínio de fluido. Pares periódicos e elementos de ordem superior exigem outro fluxo de preparação. Gere e verifique novamente a malha após modificar as condições de contorno.

### Executável portátil para Windows

Extraia o ZIP **Windows x64** inteiro e abra **FoamStudio.exe**. O pacote inclui o Python e as bibliotecas da interface. Para gerar malhas Gmsh, selecione o seu `gmsh.exe` em **Malha**. A verificação e a simulação usam o OpenFOAM no WSL.

Para gerar o pacote a partir do código-fonte, rode `python packaging/build_windows.py workspace/FoamStudio-Windows-x64` com CPython completo para Windows e MinGW-w64 no `PATH`.
Também é possível informar `--runtime /caminho/runtime` para copiar um runtime
privado CPython 3.12+ com Tkinter e arquivo `._pth`. Use `--source-commit HASH`
para registrar a origem em `BUILDINFO.json`; a validação executa o Python incluído
no pacote. O destino do pacote portátil deve ser uma pasta nova.

### Editor de contornos e turbulência

### Fluxo 3D

1. Em **Geometria**, escolha **Dimensão → 3D** e ajuste as dimensões iniciais. Em **Montar com formas**, adicione caixas, cilindros, esferas, cones, prismas ou elipsoides nas abas **Domínio** e **Obstáculos**. Use as vistas **Iso**, **XY**, **XZ** e **YZ**. Arraste o fundo para girar, uma forma para movê-la em XY ou use Shift para movê-la em Z. As posições e dimensões também podem ser digitadas.
2. **Construir geometria** prepara a união dos volumes de fluido e a subtração dos obstáculos no OpenCASCADE. Em **Malha**, gere a malha **Gmsh 3D · tetraedros**. A montagem precisa resultar em um volume fluido conectado. As formas paramétricas continuam no projeto.
3. Em **Física**, gire a malha e clique numa face CAD para atribuir entrada, saída, parede ou deslizamento. Regere e confira a malha ao mudar a atribuição. Faces planas nos extremos X recebem entrada e saída inicialmente. Se o domínio não tiver essas faces, escolha manualmente as aberturas.
4. Em **Resultados**, gire a superfície, ative as linhas da malha, passe o mouse para consultar o valor da célula ou selecione cortes X/Y/Z. Em malhas cartesianas e tetraédricas, **Linhas 3D** lança sementes de um plano X ajustável. **Abrir no ParaView** abre o caso para filtros adicionais.

Na etapa **Malha**, use **Corte X/Y/Z** e ajuste a posição em metros para inspecionar o interior. **Só obstáculos** exibe as faces identificadas e **Inspecionar obstáculos** lista os patches e suas contagens. Essas ferramentas também podem ser usadas sobre uma malha reprovada pelo `checkMesh`. Em **Resultados**, os cortes também aceitam células não convexas de malhas snappyHexMesh.

O Gmsh 3D usa a esfera CAD e uma discretização de superfície compatível com os tamanhos da malha. Quando **Junto ao sólido** é informado, o valor controla a resolução junto às superfícies CAD. Durante a conversão, tetraedros com determinante baixo são subdivididos localmente com um ponto interno e as faces originais são preservadas. O snappyHexMesh usa esferas e cilindros analíticos. Em uma montagem com uma caixa de fluido, mantém os obstáculos da montagem com coordenadas locais à caixa.

Em um projeto 2D, abra **Geometria → Montar com formas**. Adicione retângulos, círculos, elipses ou triângulos e ajuste o tamanho e a posição na vista ou nos campos numéricos. Use Ctrl para selecionar várias formas. Os botões **Fluido**, **Obstáculo** e **Construção** definem a função da seleção. **Construir geometria** une as formas de fluido e subtrai os obstáculos. Formas de construção ficam disponíveis como referência e não entram na malha. **Guardar formas** conserva os objetos para editar depois. **Arquivo → Salvar** grava a montagem e o contorno construído no projeto.

As abas **Domínio** e **Obstáculos** definem o destino das novas formas. A paleta também oferece quadrado, setor circular, semicírculo, retângulo arredondado, cápsula, trapézio, paralelogramo, pentágono, hexágono, octógono e estrela. Os novos perfis curvos dessa paleta são discretizados em segmentos.

Em **Física**, clique na linha que deseja configurar em 2D ou numa face visível do domínio de caixa em 3D. O menu oferece entrada, saída, parede sem deslizamento, deslizamento e periodicidade quando aplicável. Para um par periódico num contorno desenhado, selecione a primeira aresta e clique na parceira. Círculos e elipses internos constituem um contorno único. Em 3D, arraste a vista para expor outras faces da caixa.

- Em **Geometria**, use **Caneta · sólido** ou **Domínio → Desenhar novo contorno**. Clique para criar os nós, clique no primeiro nó para fechar e use **Aplicar**. Em **Domínio → Editar nós e curvas**, use **Nós** para arrastar vértices ou clique em uma aresta para inserir um nó. **Bézier** cria uma curva ao clicar na aresta. Arraste as alças para moldá-la e use **Reta** para endireitar o trecho selecionado. **Desfazer** e **Excluir nó** funcionam também com Ctrl+Z e Delete quando a vista está em foco.
- Em **Operações**, use **Unir ao domínio** para acrescentar uma região, **Subtrair do domínio** para recortar e **Intersectar com o domínio** para manter a área comum. Com um sólido selecionado, o editor usa esse sólido como operando. Arraste-o sobre a borda com **Mover** e clique em **Aplicar**. Sem seleção, desenhe o segundo contorno com a **Caneta**. A união precisa resultar em uma única região conectada. O recorte interno torna-se um obstáculo com parede.
- As condições existentes acompanham as arestas preservadas e as bordas novas começam como paredes. Pares periódicos só permanecem quando os dois lados continuam compatíveis. Ao estender o contorno para coordenadas negativas, o editor desloca o conjunto para o primeiro quadrante e amplia a prancheta.
- O Gmsh recebe as curvas Bézier do domínio. Operações booleanas calculam cruzamentos a partir de uma aproximação poligonal. Curvas que sobrevivem inteiras voltam a ser Bézier e os trechos cortados podem ficar segmentados. Selecione dois sólidos com Ctrl para as operações entre sólidos. A ordem da lista define A e B.
- Em **Física**, abra **Editar faces do contorno ou dos sólidos**. Selecione qualquer aresta do polígono para atribuir entrada, saída ou parede. Para periodicidade, selecione dois lados externos que se sobreponham por translação e tenham normais opostas. Círculos e elipses mantêm um patch por objeto.
- Em **Solver**, selecione **Permanente** ou **Transiente** e escolha o modelo de escoamento. **Todos os modelos / custo…** abre o catálogo ordenado do menor para o maior custo típico, com busca, família, descrição e disponibilidade. Em **Física**, informe a intensidade como fração e a escala de comprimento em metros.
- **Permanente** usa `simpleFoam` para um campo estacionário. **Transiente** usa `pimpleFoam` para acompanhar a evolução no tempo. Informe Δt em segundos e o número de passos e acompanhe o número de Courant no console.
- No executável portátil, as malhas 2D geradas e os resultados não estruturados são desenhados em uma imagem por quadro com um renderizador nativo de CPU. Em **Resultados**, ative **Malha** quando quiser inspecionar as arestas por cima do campo.

O exemplo `examples\canal2d-contorno-urans.foamstudio.json` reúne contorno desenhado, obstáculo poligonal, periodicidade e URANS.

### Catálogo completo de turbulência incompressível

O catálogo cobre os 34 fechamentos registrados na biblioteca incompressível do
OpenFOAM v2606: laminar, 19 RANS, SAS, seis DES e sete LES. Os modelos de outras
físicas, como escoamentos compressíveis, multifásicos e modelos constitutivos
viscoelásticos, exigem outros solvers e não são tratados como fechamentos de
turbulência deste solver incompressível. A reologia do fluido continua em Física.

A lista segue esta estimativa de custo do caso completo, considerando resolução
apropriada: laminar, Spalart–Allmaras, RANS de duas equações, transição/relaxação
elíptica, tensões de Reynolds, SAS/DES e LES. Modelos dentro da mesma faixa podem
trocar de posição em medições reais. Malha, tempo simulado, Δt, convergência,
tratamento de parede e hardware dominam o tempo total; a lista não é um benchmark
nem uma indicação de qual modelo representa melhor o seu escoamento. Selecionar
laminar não configura automaticamente uma simulação DNS.

| Família | Modelos |
| --- | --- |
| RANS | SpalartAllmaras, kEpsilon, kOmega, RNGkEpsilon, realizableKE, kOmegaSST, GEKO, LamBremhorstKE, LaunderSharmaKE, LienLeschziner, qZeta, ShihQuadraticKE, LienCubicKE, kkLOmega, kOmegaSSTLM, kEpsilonPhitF, LRR, SSG, EBRSM |
| SAS | kOmegaSSTSAS |
| DES | SpalartAllmarasDES, SpalartAllmarasDDES, SpalartAllmarasIDDES, kOmegaSSTDES, kOmegaSSTDDES, kOmegaSSTIDDES |
| LES | Smagorinsky, WALE, sigma, kEqn, dynamicKEqn, dynamicLagrangian, DeardorffDiffStress |

LES, DES e SAS selecionam **Transiente** automaticamente e requerem geometria
3D. O catálogo e o seletor mostram apenas os modelos compatíveis com a dimensão,
versão e perfil de cálculo atuais. O botão **?** ao lado do modelo e o **(?)**
em cada linha do catálogo explicam o fechamento, a aplicação, os campos e o custo.
Um domínio estreito pode usar LES se continuar tridimensional, com resolução
suficiente em Z; uma lâmina 2D com faces `empty` não resolve os turbilhões 3D.
Eles usam transporte
de velocidade com interpolação linear, tempo de segunda ordem, filtro/delta do
modelo e os campos adicionais exigidos por ele. RANS convencionais funcionam em
permanente e transiente; os modelos de transição e de baixo Reynolds exigem malha
adequada junto às paredes. O aplicativo grava as tensões como campos tensoriais,
as equações auxiliares e as respectivas condições de contorno.

LES precisa de resolução espacial e temporal suficiente para os grandes
turbilhões e de condições de entrada representativas. A entrada padrão permanece
uniforme: intensidade e comprimento inicializam os campos do fechamento e não
geram flutuações de velocidade resolvidas na entrada. Use desenvolvimento a
montante ou um precursor quando necessário e descarte o transiente inicial antes
de obter estatísticas. As condições padrão LES/DES usam `nutUSpaldingWallFunction`;
avalie a resolução e o tratamento de parede no seu caso. O exemplo
`examples/canal3d-les-wale.foamstudio.json` é um ponto de partida de configuração,
sem comprovação de independência de malha ou convergência estatística.

**Compatibilidade:** GEKO requer v2606 e fica indisponível em v2512. O perfil
CFD–DEM usa OpenFOAM Foundation 6: não oferece GEKO, EBRSM, kEpsilonPhitF, sigma,
kOmegaSSTDDES ou kOmegaSSTIDDES, mas acrescenta v2f. O catálogo mostra essas
diferenças; o preparo rejeita escolhas incompatíveis antes da execução. No
CFD–DEM, mantenha Courant alvo zero e o passo fixo do acoplamento.

Referências: [registro dos modelos incompressíveis](https://api.openfoam.com/2606/turbulentTransportModels_8C_source.html),
[LES](https://doc.openfoam.com/2306/tools/processing/models/turbulence/les/) e
[DES](https://doc.openfoam.com/2306/tools/processing/models/turbulence/des/).

Interface desktop para preparar casos CFD com OpenFOAM. O aplicativo organiza geometria, malha, física, solver e resultados. Ele gera malhas com as ferramentas nativas do OpenFOAM, executa escoamentos incompressíveis via WSL e apresenta a convergência e os campos calculados.

## Abrir no Windows

```powershell
.\.venv\Scripts\python.exe -m foamstudio
```

Se precisar recriar o ambiente virtual, execute `python -m venv .venv` na pasta do projeto. Use Python 3.12 ou posterior com Tkinter. O aplicativo inicial usa apenas a biblioteca padrão.

Use **Abrir** para carregar `examples\canal2d.foamstudio.json`, ou **Novo** para criar um caso próprio. Ajuste as dimensões em **Geometria** e a contagem de células em **Malha**. Com o OpenFOAM disponível, **Gerar e verificar malha** cria uma nova pasta ao lado do JSON do projeto e exibe o relatório na tela **Malha**. O console no painel inferior acompanha os utilitários e pode ser recolhido pelo botão **Console**.

## OpenFOAM

O adaptador usa OpenCFD OpenFOAM **v2606** por padrão. Ele procura o `bashrc` da versão selecionada nas instalações de pacote, em `/opt` e na pasta pessoal do Linux. A distribuição WSL e o caminho de ativação podem ser configurados por linha de comando. A ponte usa Bash e Python 3 no Linux.

```powershell
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu diagnose
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu mesh .\examples\canal2d.foamstudio.json
```

Substitua `Ubuntu` pelo nome exato que aparece em `wsl --list --verbose`, ou retire `--distro Ubuntu` para usar a distribuição padrão. Caso o OpenFOAM esteja instalado em outro diretório, passe `--bashrc /caminho/OpenFOAM-v2606/etc/bashrc` antes de `diagnose` ou `mesh`.

### Instalação no Ubuntu 24.04

No terminal do Ubuntu, confira as versões oferecidas pelo APT.

```bash
apt-cache policy openfoam2606 openfoam2512
```

Se o repositório OpenCFD ainda não estiver configurado, use o script de configuração oficial e repita a consulta. O script registra a chave e o repositório e atualiza o índice de pacotes.

```bash
curl -fL https://dl.openfoam.com/add-debian-repo.sh -o openfoam-repo.sh &&
    sudo bash openfoam-repo.sh
apt-cache policy openfoam2606 openfoam2512
```

Se houver uma candidata final v2606, simule a instalação com `apt-get -s install --no-install-recommends openfoam2606` e instale com `sudo apt-get install --no-install-recommends openfoam2606`. O aplicativo usa essa versão ao iniciar normalmente.

Se o índice oferecer apenas uma candidata v2606 com `~rc`, a v2512 final é uma opção para testar o primeiro fluxo. Use apenas o pacote de ferramentas e bibliotecas para limitar espaço de instalação.

```bash
apt-get -s install --no-install-recommends openfoam2512
sudo apt-get install --no-install-recommends openfoam2512
```

No PowerShell, selecione explicitamente a v2512 para diagnosticar e abrir a interface.

```powershell
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu --foam-version 2512 diagnose
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu --foam-version 2512
```

Os pacotes são instalados no ext4 do Ubuntu e ocupam espaço onde o VHDX está armazenado. O `df` do Ubuntu mostra a capacidade virtual. A estimativa de espaço do APT deve ser comparada com o espaço livre do volume Windows que armazena esse VHDX. Os arquivos de projeto e de malha continuam no D: quando o projeto é aberto a partir do D:.

## Casos e qualidade

- A geometria usa metros e origem em `(0, 0, 0)`. No plano XY, `nz` é sempre 1 e as duas faces perpendiculares a Z pertencem ao patch `frontAndBack`, de tipo `empty`. Em 3D, são dois patches do tipo `wall`.
- Na configuração inicial, a entrada e a saída estão em X. Em **Física**, atribua uma entrada normal, uma saída de pressão e escolha parede, deslizamento ou periodicidade para as outras faces. A periodicidade liga faces opostas de mesma malha. Alterar o tipo geométrico da fronteira requer gerar a malha novamente.
- Em **Malha**, a vista à direita mostra a prévia ou as arestas geradas para o O-grid, a seção snappy e o refino local 2D. O painel à esquerda mostra a qualidade calculada pelo `checkMesh`.
- Cada execução preserva os parâmetros, dicionários e logs em uma pasta própria. O `polyMesh` fica em `constant/polyMesh`. Quando o `checkMesh` retorna, a interface grava o resumo em `quality.json`.
- O projeto pode ter espaços no nome ou no diretório. Quando necessário, o FoamStudio passa ao OpenFOAM um caminho temporário no Linux que aponta para a pasta real do caso.
- O diagnóstico segue a saída do `checkMesh -constant -allTopology -allGeometry`. O caso inclui `fvSchemes` e `fvSolution` para que o verificador leia a malha de volumes finitos. Um resultado incompleto ou uma interrupção do verificador deixa o diagnóstico indeterminado. A aprovação é referente às verificações da malha feitas pelo OpenFOAM. A adequação física e a independência de malha dependem do estudo de convergência para o caso.

## Arquitetura

| Módulo | Responsabilidade |
| --- | --- |
| `project.py` | Parâmetros de geometria e resolução, validação e persistência JSON |
| `geometry.py`, `navigation.py` | Primitivas, classificação de fronteiras e câmera de navegação |
| `mesh.py` | Geração dos dicionários `blockMesh` e organização de execuções |
| `quality.py` | Extração de contagens, métricas e mensagens do `checkMesh` |
| `simulation.py`, `solution_results.py` | Preparação do caso laminar, execução do solver e leitura de campos e resíduos |
| `field_data.py`, `analysis_views.py` | Mapeamento das células OpenFOAM, cortes e gráfico de convergência |
| `backend.py`, `bridge.sh`, `supervise.py` | Transporte WSL/Linux, ativação da versão e supervisão de processos |
| `ui.py`, `viewport.py` | Janela, propriedades, prévia, console e painel de qualidade |
| `__main__.py` | Entrada para GUI e operações por linha de comando |

O visualizador interno usa a topologia do `polyMesh` ASCII, incluindo o O-grid e a seção snappy em 2D. Em malhas cartesianas 3D, exibe cortes XY por camada de células. Para inspecionar malhas e campos do método **snappyHexMesh 3D**, abra `case.foam` no ParaView.

## Montar a geometria e navegar nas vistas

- Em **Geometria**, adicione retângulos, círculos, elipses e triângulos em 2D. Em 3D, escolha caixas, cilindros, esferas, cones, prismas triangulares e elipsoides. Em 2D, o obstáculo ocupa toda a espessura. O contorno do obstáculo recebe parede sem deslizamento e o fluido ocupa o espaço externo a ele.
- Clique no obstáculo e arraste-o para deslocar em XY. Arraste a alça amarela para alterar o tamanho proporcionalmente. Para digitar medidas ou modificar Z, use **Editar**. A roda do mouse dá zoom. Arraste com o botão direito para transladar a vista ou arraste o fundo com o botão esquerdo para girar a vista 3D.
- **Condições de contorno** abre a aba **Física** direto da Geometria. Em **Resultados**, o menu **Colormap** troca a escala de cores.

| Método de malha | Aplicação |
| --- | --- |
| Cartesiana uniforme | Células de tamanho constante por eixo em 2D e 3D |
| Hexaédrica graduada | Define a razão entre a última e a primeira célula em cada eixo |
| Gmsh 2D | Gera triângulos ou recombina em quadrângulos. Refina pela distância aos sólidos e emparelha fronteiras periódicas. |
| Refino local 2D | Concentra células cartesianas numa faixa ao redor de um ou mais obstáculos |
| `snappyHexMesh` · seção 2D | Ajusta uma lâmina aos obstáculos e extrai uma única camada no plano XY |
| O-grid 2D | Distribui hexaedros em quatro blocos curvos ao redor de um círculo ou elipse |
| `snappyHexMesh` | Refina e ajusta a malha de base 3D às superfícies dos obstáculos. Exige pelo menos um obstáculo e duas células em cada eixo. |

As malhas cartesianas recortam sólidos por meio de `topoSet` e `subsetMesh`. A parede segue as faces das células e fica escalonada em contornos oblíquos e curvos. Mantenha os obstáculos afastados da camada externa.

### Regiões vermelhas e refino nas paredes em 2D

Em **Malha → Método**, escolha entre Gmsh triangular, quadrangular dominante,
adaptativa BAMG, cartesiana uniforme, graduada, refino local, seção snappy e O-grid.
A opção quadrangular dominante pode manter triângulos nas transições.

Em **Geometria → Regiões de refinamento**, escolha retângulo, círculo ou elipse e
clique em **Adicionar refino**. Defina o tamanho de célula em metros, menor que o
tamanho geral. A região aparece em vermelho sobre o fluido: arraste seu interior
para mover, as alças X/Y para dimensionar e a alça circular para girar. **Editar
região** permite informar coordenadas e dimensões exatas; Ctrl+Z desfaz a edição.
Ela controla o tamanho da malha no fluido, sem criar um sólido, furo ou parede.
Pode haver várias regiões; na sobreposição prevalece o menor tamanho. A transição
externa configurável se aplica ao Gmsh; zero calcula uma faixa automática.

Em **Malha**, ative **Refinar paredes externas** e informe tamanho e faixa em
metros. Esse controle é independente de **Refinar junto aos obstáculos** e usa
apenas fronteiras externas do tipo parede ou deslizamento, excluindo entradas,
saídas e pares periódicos. Nas opções cartesianas e snappy, o tamanho solicitado
é atingido por níveis de subdivisão; o tamanho real pode ficar menor. Zero usa
uma estimativa automática no Gmsh e os níveis de refino nos outros geradores.
O-grid mantém seus próprios controles radiais e não aceita regiões livres.

Malhas 2D importadas oferecem **preservar células** e opções para **regerar**
como triangular, quadrangular ou BAMG. Adicionar uma região ou ativar refino de
paredes seleciona a regeração triangular. Ela reconstrói os contornos existentes,
incluindo furos e nomes das fronteiras; curvas de um arquivo MSH permanecem
representadas pelos segmentos disponíveis nele. Os pares periódicos precisam
ter segmentos correspondentes por translação.

Após editar, clique em **Gerar e verificar malha** para aplicar o refino e ver as
arestas reais. A simulação exige a aprovação do `checkMesh`. O exemplo
`examples/canal2d-regioes-refino.foamstudio.json` combina região vermelha e paredes.

### Gmsh 2D e condições periódicas

1. Abra `examples\canal2d-gmsh-periodico.foamstudio.json` e entre em **Malha** pela navegação lateral.
2. Se tiver o Gmsh no `PATH` ou no mesmo ambiente Python, o programa o detecta automaticamente. No Windows, também dá para baixar o [Gmsh](https://gmsh.info/#Download), extrair o ZIP e indicar seu `gmsh.exe` em **Selecionar Gmsh**.
3. Escolha o algoritmo e clique em **Gerar e verificar malha**. O caso de exemplo usa Delaunay e já tem as faces Y periódicas. Para ligar ou desligar o par Y de uma vez, use o botão **Periódica Y**. A aba **Física** permite configurar X, Y e as condições por face.

O motor oferece Automático, Delaunay, Frontal-Delaunay, MeshAdapt, BAMG e Frontal para quadrângulos. **Recombinar em quadrângulos** pode produzir uma combinação de triângulos e quadrângulos. Os valores zero nos tamanhos de célula usam uma estimativa automática. A faixa de refino faz a transição de tamanho junto ao sólido. O caso gravado inclui `geometry.geo` e `geometry.msh`. O FoamStudio extruda os elementos do plano em uma camada e preserva o nome das paredes, a entrada, a saída e os pares periódicos para o OpenFOAM.

A geração Gmsh ocorre no sistema onde o FoamStudio foi iniciado. A verificação `checkMesh` e a execução do solver usam o ambiente OpenFOAM configurado. As opções anteriores de malha seguem disponíveis para projetos 2D e 3D.

### Concentração de células perto dos obstáculos

Abra `examples\canal2d-refino-local.foamstudio.json` e vá a **Malha**. O método **Refino local 2D** destaca as células de base selecionadas em torno do círculo e da elipse. **Faixa de refino (m)** é a distância até o contorno do objeto. **Níveis de refino** define quantas rodadas de subdivisão em XY serão aplicadas na faixa. Depois de gerar, a vista mostra as arestas do `polyMesh`.

O refinamento ocorre antes do recorte dos sólidos e antes da simulação. A região refinada permanece fixa durante o cálculo e mantém uma camada em Z. As paredes continuam acompanhando as faces cartesianas. A interface usa ferramentas nativas do OpenFOAM e aceita as primitivas 2D do montador.

### Seção 2D com snappyHexMesh

Escolha **snappyHexMesh · seção 2D** em **Malha** em um domínio retangular com obstáculos, ou abra `examples\canal2d-snappy.foamstudio.json`. O gerador cria uma lâmina temporária com quatro células em Z na malha de base, prolonga os obstáculos através dela e roda o snappy. O círculo usa um cilindro analítico. Os demais sólidos 2D usam superfícies STL extrudadas.

A **Faixa de refino** define a distância do contorno até o nível selecionado. Com dois ou mais níveis, uma faixa de transição com um nível a menos se estende até o dobro da distância. A face frontal da lâmina é extrudada para a espessura definida no projeto com uma única célula em Z. A nova malha preserva as fronteiras do domínio e as paredes internas e usa `frontAndBack` do tipo `empty`.

O `checkMesh` roda com as verificações completas sobre a malha 2D, e o solver exige aprovação. A topologia temporária fica na pasta `snappy3d-polyMesh` para inspeção.

As células com faces laterais quase coplanares nas transições de tamanho são subdivididas durante a extração. Se o último caso correspondente foi reprovado por concavidade e conserva a lâmina, **Gerar e verificar malha** reaproveita a lâmina salva e executa novamente a extração e a verificação. O exemplo usa um nível de refino e uma faixa de 0,008 m.

### Malha ajustada à geometria em 2D

Abra `examples\canal2d-ogrid.foamstudio.json` e selecione **Malha** para ver a prévia. O exemplo gera 2.232 hexaedros com uma camada em Z. Em **O-grid 2D**, os campos **Células X** e **Células Y** controlam as subdivisões por lado externo. **Camadas radiais** define o número de células entre o obstáculo e o exterior. **Concentração** é a razão entre a largura da última célula, perto do limite externo, e a largura da primeira, junto ao obstáculo. O valor 1 mantém o espaçamento radial uniforme.

Clique em **Gerar e verificar malha** para substituir a prévia pelas arestas do `polyMesh` produzido por `blockMesh`. Em **Resultados**, use a reprodução do transiente para ver os campos sobre essa malha. O O-grid aceita um círculo ou uma elipse dentro de um domínio retangular. O refinamento por diferenças de velocidade durante o transiente continua disponível para as malhas cartesianas.

## Primeira simulação

1. Abra um projeto em **Geometria** e gere a malha em **Malha**. Veja a aprovação na própria tela.
2. Em **Física**, confira entrada, saída, viscosidade e paredes. O caso inicial usa entrada com velocidade uniforme de 0,1 m/s, saída com pressão cinemática zero, viscosidade cinemática de 0,001 m²/s e paredes sem deslizamento. Para modelos turbulentos, informe a intensidade como fração, por exemplo 0,05 para 5%, e a escala de turbulência em metros.
3. Em **Solver**, escolha o regime e o modelo. Informe o limite de iterações para permanente ou o número de passos e o passo temporal para transiente. **Núcleos da CPU** define a quantidade de processos MPI. O gráfico logarítmico acompanha os resíduos iniciais durante a execução e carrega o histórico gravado ao reabrir o projeto.
4. Em **Resultados**, selecione um campo e um instante gravado. Passe o cursor sobre a vista para ler o valor por célula e use **Malha** para sobrepor as arestas. Em caixas 3D, selecione a camada Z para inspecionar um corte XY.
5. Veja o resumo de continuidade, velocidade, pressão e vazão. O balanço de vazão é calculado quando há fluxo por face gravado pelo solver.

O OpenFOAM usa pressão cinemática `p/ρ` em m²/s². As execuções permanentes usam `simpleFoam` e as transientes usam `pimpleFoam`. Cada execução grava um log do solver, `result.json`, `residuals.csv` e `case.foam`. No regime permanente, o resumo indica se o solver confirmou a convergência. No transiente, o gráfico usa tempo físico e o solver grava os campos em cada passo para reprodução.

### Salvar, reabrir e exportar

- **Salvar** grava a configuração editável em `.foamstudio.json`. Mantenha a pasta de casos ao lado do JSON para reabrir os resultados a partir desse arquivo.
- **Projeto ZIP** reúne a configuração atual, a malha correspondente e a última simulação dela, quando disponíveis. Para retomar em outro local, selecione o ZIP em **Abrir** e escolha onde restaurar a pasta.
- Em **Resultados → Exportar resultados**, selecione OpenFOAM para copiar um caso nativo completo. No ParaView, abra `case.foam` na pasta exportada e clique em **Apply**. Mantenha as pastas de malha e de tempos junto do arquivo marcador.
- **Abrir no ParaView** inicia o ParaView instalado com o caso da simulação. Se solicitado, selecione o executável do ParaView na primeira execução.
- Os outros formatos são VTK XML, VTK legado, EnSight Gold, CSV por célula com resíduos e JSON de resumo. Também é possível gerar todos de uma vez em subpastas. VTK, EnSight e CSV usam os utilitários do OpenFOAM no WSL. O CSV reúne coordenadas dos centros, velocidade, pressão cinemática e os campos de turbulência disponíveis para os tempos gravados.
- Para ajustar a altura do **Console**, arraste a barra acima do texto em qualquer ponto da largura. Com a barra em foco, as setas para cima e para baixo também ajustam a altura.

### Scripts e linhas de corrente

- Em **Scripts → Salvar modelo Python**, salve um exemplo com a função `build(project)`. Ela recebe um objeto `Project`. Use `dataclasses.replace` para retornar a nova geometria, sólidos ou configurações de malha. Escolha seu arquivo Python em **Executar script de geometria**. O FoamStudio aplica a geometria à sessão atual. Use **Arquivo → Salvar** para gravar.
- Em **Resultados**, ative **Linhas de corrente** para traçar a direção da velocidade no instante selecionado. Em **Traçado**, escolha sementes em grade, sobre uma linha ou em um ponto. Para linha ou ponto, use **Posicionar na vista**. O painel também controla sentido, comprimento máximo, setas, cor e fundo. A vista integra no plano XY e, para malhas estruturadas 3D, usa a camada Z selecionada.
- Use o menu de velocidade ao lado de **Reproduzir** para rever o transiente entre 0,25× e 4×. Esse ajuste controla o intervalo entre quadros na tela.

Com a malha já aprovada, a linha de comando equivalente é:

```powershell
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu simulate '.\workspace\Canal retangular.foamstudio.json'
```

### Adaptação transiente — interface temporariamente desativada

O controle **Adaptar malha durante o transiente** e seus parâmetros foram
retirados da interface por enquanto. As novas execuções iniciadas na interface
usam malha fixa. O refinamento de paredes e as regiões vermelhas de Geometria
continuam disponíveis e são aplicados antes da simulação. O código e a leitura
dos resultados adaptativos antigos permanecem para compatibilidade.

Na implementação anterior, o indicador em malhas Gmsh/snappy era o gradiente de
velocidade entre células vizinhas. Os exemplos adaptativos continuam executáveis
pela API/CLI; a leitura direta MPI requer uma malha fixa.

A adaptação aplica um nível de refino e subdivide também as células vizinhas quando necessário para compatibilizar as arestas. Mantém uma camada em Z, faces `empty` e os pares periódicos. O `checkMesh` verifica cada alteração. Regiões cuja subdivisão muda recebem pressão e velocidade médias ponderadas por área. O solver reinicia o trecho com esses campos.

Nas malhas cartesianas sem regiões ou refino de paredes externas, a adaptação usa `refineMesh` em XY e o salto relativo `|Uvizinha − Ucélula| / Uentrada`. O refino cartesiano é cumulativo. Com regiões ou paredes refinadas, usa o indicador de gradiente e a adaptação de polígonos descrita acima. O primeiro quadro gravado com uma topologia nova inclui seu `polyMesh`.

### Aceleração por GPU

**Usar GPU** requer uma instalação OpenFOAM v2606 compilada para GPU. O FoamStudio seleciona essa instalação para o solver e usa um processo por simulação. Inicie o aplicativo com o caminho Linux para o `bashrc` da compilação GPU para liberar a opção.

```powershell
.\.venv\Scripts\python.exe -m foamstudio --distro Ubuntu --gpu-bashrc /opt/OpenFOAM-gpu/etc/bashrc
```

A documentação e os requisitos de compilação estão no [guia oficial da versão v2606](https://www.openfoam.com/news/main-news/openfoam-v2606/infrastructure#gpu) e no [projeto GPU](https://gitlab.com/openfoam/gpu/openfoam-ecse/-/wikis/home).

## Testes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

A suíte roda também com `python -m pytest` quando Pytest estiver disponível. Os testes de integração do orquestrador usam um processo substituto de teste. O procedimento para validar o executável real consta no registro de progresso.


### Periodicidade no CFD–DEM

O DEM herda automaticamente os pares periódicos do CFD por translação em X, Y ou Z.
Nos contornos 2D nativos, as faces podem ter recortes de obstáculos: as aberturas
opostas precisam ter a mesma área e malhas coincidentes por translação, verificadas
nó a nó. Fronteiras inclinadas ou rotacionais são rejeitadas. Configure as faces em
Física e gere novamente a malha antes de executar o caso acoplado.

A caixa DEM usa os mesmos limites físicos do domínio CFD em X/Y (e em Z para esferas); as faces periódicas não entram
nas paredes ou saídas DEM. A inserção verifica contato com imagens periódicas de
outras partículas e paredes. Os campos auxiliares do CFDEM também recebem condições
`cyclic`, e os resultados e a exportação para ParaView mostram a imagem periódica
correta sem alterar IDs ou velocidades.

Na primeira execução periódica, o perfil compila uma correção do mapeamento por
coordenada na versão pública do CFDEM. Isso requer suas fontes e permissão de
compilação no perfil; o instalador gerencia essas fontes no diretório do usuário.
O modelo de cilindros 2D inclui as imagens nas áreas ocupadas e nos braços de torque.
A periodicidade artificial em Z do disco DEM 2D permanece separada da periodicidade
física do fluido no plano XY.

Os ensaios de regressão incluem travessia em Y com dois processos MPI, tanto com
esfera 3D quanto com cilindro 2D em malha Gmsh, verificando ID e volume ocupado.

### Gravidade no CFD e no DEM

Em **Física → Gravidade**, ligue ou desligue o campo gravitacional, escolha
**−X, +X, −Y, +Y, −Z ou +Z** e informe a intensidade em **m/s²**. O vetor
resultante aparece na tela e é salvo no projeto. Em 2D no plano XY, use X ou Y;
as direções Z requerem um projeto 3D. Mudar a gravidade não exige gerar a malha novamente.

No **CFD–DEM**, a configuração é compartilhada: o peso no DEM e o empuxo do
fluido usam o mesmo vetor. Desligar remove a força gravitacional DEM e zera `g`
no CFD. Esses modelos de acoplamento trabalham com pressão sem a parcela
hidrostática; a força do fluido não recebe uma segunda aceleração uniforme.

No **CFD isolado**, ligar adiciona uma fonte de aceleração uniforme à equação
de momento dos solvers incompressíveis. A pressão calculada inclui a parcela
hidrostática. As condições de pressão nos contornos de fluxo imposto são
ajustadas para manter o fluxo prescrito. Este controle não adiciona efeitos
térmicos ou variação de densidade.

Projetos antigos preservam o comportamento anterior: gravidade de 9,81 m/s²
em −Y no CFD–DEM, e desligada no CFD isolado. O tutorial de sedimentação também
oferece ativação, direção e intensidade na seção Física. Salve a configuração
e inicie uma nova execução para aplicá-la; execuções em andamento são preservadas.

### Ver e programar a inserção em Física

No modo CFD–DEM, abra **Física → Partículas**. A prévia mostra os centros das partículas
e o diâmetro físico; partículas muito pequenas têm representação mínima de 4 pixels.
Escolha **Malha / posições importadas**, **Linha** ou **Nuvem**, ajuste o centro e o
tamanho da região em metros e a velocidade inicial em m/s. A nuvem é reproduzível
pela semente. A inserção automática precisa da malha gerada para mostrar seus centros.
As posições são verificadas contra o fluido, as paredes e outras partículas antes da execução.

Arraste uma partícula ou a cruz azul para mover a região. Para ajustar só um centro,
selecione **Uma partícula**. Em 3D, escolha o plano de arraste **XY**, **XZ** ou **YZ**
e uma vista em que esse plano esteja visível. Mover um centro individual converte a
prévia em uma agenda explícita. Em 2D, os cilindros ficam no meio da camada em Z.
Use a barra abaixo da vista para percorrer os instantes de inserção; ela mostra as
posições previstas de nascimento, sem simular as trajetórias.

Em **Quando inserir**, escolha todas no início, uma taxa em partículas por segundo ou
um lote a cada N **passos DEM**. O total limita a quantidade solicitada; a primeira
partícula/lote entra no primeiro passo configurado (zero por padrão). A taxa por
segundo distribui os eventos no tempo e arredonda cada instante para o próximo
passo DEM. O intervalo por passos usa os subpassos DEM, não os passos CFD.
Configure tempo suficiente no Solver para conter toda a agenda.

**Importar Python** aceita a função inicial `particles(project)` e também
`insertion(project)`, que gera dicionários com `step` **ou** `time_s`, `position`
(X Y em 2D, ou X Y Z) e `velocity` opcional (Vx Vy Vz). Exemplo:

```python
def insertion(project):
    for i in range(10):
        yield {"time_s": i * 0.1, "position": (0.2, 0.1), "velocity": (0.1, 0, 0)}
```

O script roda uma vez e a agenda fica salva no projeto. **Exemplo Python**
gera um modelo; há também `examples/insercao_programada.py`. Agendas importadas em
segundos são convertidas para passos DEM na importação; se mudar o passo DEM,
reimporte para manter os mesmos tempos físicos. A primeira execução programada
compila o modelo de comandos CFDEM no ambiente instalado.

Clique **Aplicar inserção** e salve o projeto. Durante a execução, cada evento
verifica se o centro está livre, incluindo imagens periódicas. Se houver uma
partícula ocupando o local, a tentativa é omitida e registrada no console e no
resultado; não é adiada. Assim, a taxa solicitada pode superar a taxa efetiva.

Nos cilindros 2D com paredes STL, o domínio artificial DEM em Z é ampliado para
acomodar a lista de vizinhos das imagens de parede do LIGGGHTS 3.8. A camada CFD
e a espessura usada na massa dos cilindros continuam sendo as da malha física.

### Parar uma simulação e visualizar partículas

Na aba Solver, **Parar simulação e salvar** solicita o encerramento com gravação
pelo OpenFOAM. Aguarde o passo em andamento e, nos modos que juntam campos, a reconstrução MPI. O resultado
parcial abre na aba Resultados, com o instante efetivamente gravado e a indicação
de parada. A função vale para CFD, CFD–DEM e malha adaptativa. **Cancelar simulação**
continua interrompendo a execução sem preparar um resultado parcial.

Ao concluir ou parar CFD–DEM, o caso recebe a série `foamlsn-paraview/particulas.pvd`
e o script `foamlsn-paraview/abrir_foamlsn.py`. **Abrir no ParaView** carrega o fluido
transparente e as partículas em laranja desde o primeiro instante, com os raios físicos.
Cilindros 2D mantêm a espessura da camada. IDs, raios e velocidades ficam disponíveis
nos dados DEM, e a animação acompanha os tempos gravados. O script também pode ser
executado por **Tools → Python Shell → Run Script** no ParaView; abrir apenas o
arquivo `case.foam` carrega somente o fluido.

A exportação DEM mantém todos os quadros do dump, mesmo quando o CFD foi
reconstruído com **Somente o último** ou **Amostra**. Havendo a série MPI completa,
a cena seleciona **Decomposed Case** automaticamente para animar também o fluido.
A reprodução inicia no primeiro quadro e termina no último passo salvo; quadros
DEM posteriores ao estado CFD concluído não são incluídos.

### Exemplo: meio poroso com grãos cruzando a periodicidade

Execute [cheesecake_periodico_2d.py](examples/cheesecake_periodico_2d.py) em
**Scripts → Executar script de geometria**. O exemplo tem trechos livres na entrada
e na saída, grãos circulares fixos e periodicidade em Y, incluindo grãos repartidos
entre as duas bordas. Os parâmetros editáveis e as instruções estão no
[guia do exemplo](examples/cheesecake_periodico_2d.md).
