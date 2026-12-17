#!/usr/bin/env bash
# A separate runtime profile for the official two-rank settling tutorial.
set -eo pipefail

mode=$1
profile=${2:-}
if [[ -z $profile ]]; then
    # Prefer the installer's managed profile; keep manual installations usable.
    # Probe in a child shell so a broken candidate cannot contaminate the next.
    for candidate in "$HOME/.local/share/foamlsn/cfdem-6/foamlsn-cfdem6.sh" \
                     "$HOME/OpenFOAM-CFDEM/foamlsn-cfdem6.sh"; do
        if [[ -r $candidate ]] && bash "${BASH_SOURCE[0]}" probe "$candidate" >/dev/null 2>&1; then
            profile=$candidate
            break
        fi
    done
    if [[ -z $profile ]]; then
        printf 'Nenhum perfil CFD–DEM válido foi encontrado no Ubuntu.\n' >&2
        printf 'Verificados: %s e %s\n' \
            "$HOME/.local/share/foamlsn/cfdem-6/foamlsn-cfdem6.sh" \
            "$HOME/OpenFOAM-CFDEM/foamlsn-cfdem6.sh" >&2
        exit 2
    fi
fi
ranks=${3:-2}
reconstruction=${4:-all}
frames=${5:-10}
solver=${6:-cfdemSolverPiso}
particle_geometry=${7:-sphere}
case_root=$PWD
driver_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ ! -r $profile ]]; then
    echo "Perfil CFD–DEM indisponível: $profile" >&2
    exit 2
fi
# OpenFOAM treats inherited positional arguments as settings or files to source.
set --
source "$profile"
if [[ ${WM_PROJECT_VERSION:-} != 6 ]]; then
    echo "O perfil CFD–DEM requer OpenFOAM Foundation 6. Versão ativa: ${WM_PROJECT_VERSION:-indisponível}." >&2
    exit 2
fi
for program in blockMesh checkMesh decomposePar reconstructPar cfdemSolverPiso mpirun; do
    command -v "$program" || { echo "Executável indisponível: $program" >&2; exit 2; }
done
printf 'CFDEM_PROFILE=%s\n' "$profile"
printf 'OpenFOAM=%s\n' "$WM_PROJECT_VERSION"
if [[ $mode == probe ]]; then
    exit 0
fi
if [[ $mode == template || $mode == template-project ]]; then
    tutorial=${CFDEM_TUT_DIR:?O perfil deve definir CFDEM_TUT_DIR}/cfdemSolverPiso/settlingTestMPI
    mkdir -p "$case_root/CFD" "$case_root/DEM"
    cp -r -- "$tutorial/CFD/0" "$tutorial/CFD/constant" "$tutorial/CFD/system" "$case_root/CFD/"
    cp -- "$tutorial/DEM/in.liggghts_run" "$case_root/DEM/"
    if [[ $mode == template-project ]]; then
        ib="$CFDEM_TUT_DIR/cfdemSolverIB/twoSpheresGlowinskiMPI/CFD"
        if [[ -r $ib/constant/couplingProperties && -r $ib/0/phiIB ]]; then
            mkdir -p "$case_root/IB"
            cp -- "$ib/constant/couplingProperties" "$ib/0/phiIB" "$case_root/IB/"
        fi
    fi
    exit 0
fi

case "$solver" in
    cfdemSolverPiso) ;;
    cfdemSolverIB)
        if ! command -v "$solver" >/dev/null; then
            printf 'Compilando cfdemSolverIB no perfil OpenFOAM 6 para o primeiro caso de fronteira imersa.\n'
            if [[ ! -s $FOAM_LIBBIN/libdynamicMesh.so ]]; then
                wmake -j 2 libso "$WM_PROJECT_DIR/src/dynamicMesh"
            fi
            if [[ ! -s $FOAM_LIBBIN/libdynamicFvMesh.so ]]; then
                wmake -j 2 libso "$WM_PROJECT_DIR/src/dynamicFvMesh"
            fi
            mkdir -p "$CFDEM_APP_DIR"
            wmake -j 2 "$CFDEM_SOLVER_DIR/cfdemSolverIB"
            command -v "$solver"
        fi
        ;;
    *) printf 'Solver CFD–DEM inválido: %s\n' "$solver" >&2; exit 2 ;;
esac

if grep -Eq '^[[:space:]]*checkPeriodicCells[[:space:]]+true[[:space:]]*;' "$case_root/CFD/constant/couplingProperties"; then
    (
        flock -x 9
        if [[ ! -f $CFDEM_LIB_DIR/.foamlsn-periodic-v1 ]]; then
            if pgrep -x 'cfdemSolver(Piso|IB)' >/dev/null; then
                echo 'Encerre as simulações CFD–DEM antes de atualizar o mapeamento periódico.' >&2
                exit 2
            fi
            python3 "$driver_dir/cfdem_periodic.py" --patch "$CFDEM_SRC_DIR"
            printf 'Compilando o mapeamento periódico por direção no CFDEM.\n'
            wmake -j 2 libso "$CFDEM_SRC_DIR/lagrangian/cfdemParticle"
            touch "$CFDEM_LIB_DIR/.foamlsn-periodic-v1"
        fi
    ) 9>"$CFDEM_LIB_DIR/.foamlsn-periodic.lock"
fi

if [[ $particle_geometry == cylinder2d ]] || grep -q 'foamlsnInsertion' "$case_root/CFD/constant/liggghtsCommands"; then
    (
        build_dir="${CFDEM_PROJECT_USER_DIR:?O perfil deve definir CFDEM_PROJECT_USER_DIR}/foamlsn-cylinder"
        source_dir="$driver_dir/assets/cfdem-cylinder"
        mkdir -p -- "$build_dir/Make"
        flock -x 9
        for file in Cylinder2D.C CircleArea.H Insertion.C Make/files Make/options; do
            if ! cmp -s -- "$source_dir/$file" "$build_dir/$file"; then
                cp -- "$source_dir/$file" "$build_dir/$file"
            fi
        done
        printf 'Verificando a biblioteca DEM (cilindros e inserção programada) no OpenFOAM 6.\n'
        wmake -j 2 libso "$build_dir"
        test -s "$CFDEM_LIB_DIR/libfoamlsnCylinder.so"
    ) 9>"$CFDEM_LIB_DIR/.foamlsn-cylinder.lock"
fi

mkdir -p "$case_root/DEM/post/restart"
cfd_root="$case_root/CFD"
# Foundation 6 also validates its physical cwd, even when -case uses an alias.
if [[ $cfd_root =~ [^A-Za-z0-9_./-] ]]; then
    stage=$(mktemp -d /tmp/foamlsn-cfdem.XXXXXX)
    publish() {
        local status=$? entry name copied=true
        trap - EXIT
        shopt -s nullglob
        for entry in "$stage/CFD/"*; do
            name=${entry##*/}
            if [[ $name == processor[0-9]* || $name == log.liggghts ||
                  ( $name != 0 && $name =~ ^[0-9]+([.][0-9]*)?([eE][+-]?[0-9]+)?$ ) ]]; then
                mv -- "$entry" "$cfd_root/" || copied=false
            fi
        done
        if "$copied"; then
            rm -rf -- "$stage"
        else
            printf 'Falha ao copiar resultados CFD–DEM. Diretório de trabalho no Ubuntu: %s\n' "$stage" >&2
            status=1
        fi
        exit "$status"
    }
    trap publish EXIT
    trap 'exit 143' TERM
    trap 'exit 130' INT
    mkdir -- "$stage/CFD"
    for entry in 0 constant system; do
        ln -s -- "$cfd_root/$entry" "$stage/CFD/$entry"
    done
    ln -s -- "$case_root/DEM" "$stage/DEM"
    cd "$stage/CFD"
else
    cd "$cfd_root"
fi
if [[ $mode != project ]]; then
    blockMesh
fi
checkMesh | tee "$case_root/checkMesh.log"
grep -q 'Mesh OK\.' "$case_root/checkMesh.log"
handler=()
if [[ $reconstruction == decomposed ]]; then
    handler=(-fileHandler uncollated)
fi
decomposePar "${handler[@]}"
mpirun -np "$ranks" "$solver" -parallel "${handler[@]}"
# CFDEM's particle output is separate from OpenFOAM's native lagrangian format.
case "$reconstruction" in
    decomposed)
        printf 'Leitura direta dos resultados processorN; sem reconstructPar.\n'
        ;;
    latest)
        printf 'Reconstruindo somente o último tempo CFD.\n'
        reconstructPar -latestTime -noZero -noLagrangian
        ;;
    all)
        reconstructPar -noZero -noLagrangian
        ;;
    sample)
        PYTHONPATH="$driver_dir/..${PYTHONPATH:+:$PYTHONPATH}" python3 -c \
            'import sys; from pathlib import Path; from foamstudio.cfdem import reconstruct_cfdem_sample; reconstruct_cfdem_sample(Path.cwd(), int(sys.argv[1]))' "$frames"
        ;;
    *)
        printf 'Modo de reconstrução inválido: %s\n' "$reconstruction" >&2
        exit 2
        ;;
esac
