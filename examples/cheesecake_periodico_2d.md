# Script: cheesecake periódico 2D — obstáculos nativos

1. Abra o FoamLSN 0.22.5 ou posterior.
2. Crie um projeto e use Scripts → Executar script de geometria.
3. Selecione `examples/cheesecake_periodico_2d.py`, incluído na pasta do aplicativo.
4. Salve o projeto e gere/verifique a malha na aba Malha.

Todos os 49 obstáculos são círculos nativos editáveis, cada um armazenado uma única
vez em project.solids. O script usa uma caixa retangular, sem Profile, recortes
manuais, arcos Bézier ou cópias adicionais dos obstáculos. A atualização do FoamLSN
cria as imagens e recorta as partes que atravessam as bordas automaticamente.
Mover ou redimensionar um círculo na interface atua no mesmo objeto físico.

Dimensões padrão: entrada livre 4 mm; bloco poroso 16 mm; saída livre 8 mm;
altura 8 mm; espessura artificial 0,1 mm; grãos circulares de 1 mm.
A porosidade-alvo de 70% vale apenas no bloco poroso, excluindo os espaços livres.
São 49 grãos físicos, com porosidade nominal de 69,934%; 7 cruzam a costura periódica.
As imagens não aumentam o número de grãos nem contam área sólida duas vezes.

X− é entrada; X+ é saída; Y− e Y+ são periódicos. Os grãos são obstáculos fixos:
as partículas DEM móveis e seus parâmetros não são criados ou redimensionados.
O script preserva as propriedades físicas do projeto; revise-as para a nova escala.

Edite os parâmetros no início do arquivo e execute novamente para regenerar.
Dimensões estão em metros. A semente 42 torna a distribuição reproduzível.
GRAOS_NA_COSTURA força centros em Y=0 para demonstrar o retorno automático;
os outros centros também podem ficar perto das bordas periódicas.
O gerador verifica a distância mínima considerando as imagens em Y e mantém
uma folga positiva. Porosidades muito baixas podem exigir outro empacotamento.

Validação da versão nativa: executor Python privado do FoamLSN, Gmsh instalado e
checkMesh do OpenFOAM, com 31.555 células aprovadas. Os nós de lower/upper coincidem
por translação. O script não executa uma simulação CFD ou CFD–DEM.
