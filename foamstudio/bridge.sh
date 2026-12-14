#!/usr/bin/env bash

mode=$1
target=$2
foam_rc=$3
shift 3

candidates=(
    "/usr/lib/openfoam/openfoam$target/etc/bashrc"
    "/usr/lib/openfoam/openfoam$target/OpenFOAM-v$target/etc/bashrc"
    "/opt/OpenFOAM-v$target/etc/bashrc"
    "/opt/openfoam$target/etc/bashrc"
    "$HOME/OpenFOAM/OpenFOAM-v$target/etc/bashrc"
    "$HOME/openfoam/OpenFOAM-v$target/etc/bashrc"
    "$HOME/OpenFOAM-v$target/etc/bashrc"
)
packages=$(command -v dpkg-query)

if [[ $mode == probe ]]; then
    if [[ -r /etc/os-release ]]; then
        cat /etc/os-release
    fi
    printf 'KERNEL=%s\n' "$(uname -r)"
    if [[ -d /mnt/d ]]; then
        df -T /mnt/d
    fi
    df -T /
    printf 'OPENFOAM_TARGET=v%s\n' "$target"
    for rc in /usr/lib/openfoam/openfoam*/etc/bashrc /usr/lib/openfoam/openfoam*/OpenFOAM-*/etc/bashrc \
        /opt/[Oo]pen[Ff][Oo][Aa][Mm]*/etc/bashrc "$HOME"/OpenFOAM/OpenFOAM-*/etc/bashrc \
        "$HOME"/openfoam/OpenFOAM-*/etc/bashrc "$HOME"/OpenFOAM-*/etc/bashrc; do
        [[ ! -r "$rc" ]] || printf 'OPENFOAM_INSTALLATION=%s\n' "$rc"
    done
    if [[ -n $packages ]]; then
        "$packages" -W -f='${db:Status-Status}\t${binary:Package}\t${Version}\n' 'openfoam*' 2>/dev/null |
            awk '$1 == "installed" {print "OPENFOAM_PACKAGE=" $2 " " $3}'
    fi
    if command -v apt-cache >/dev/null; then
        apt-cache policy openfoam2606 openfoam2512
    fi
fi

if [[ $foam_rc == auto ]]; then
    foam_rc=
    for rc in "${candidates[@]}"; do
        if [[ -r "$rc" ]]; then
            foam_rc=$rc
            break
        fi
    done
fi

if [[ -n $foam_rc ]]; then
    if [[ ! -r $foam_rc ]]; then
        printf 'OpenFOAM: arquivo de ativação indisponível: %s\n' "$foam_rc" >&2
        exit 3
    fi
    # OpenFOAM configures its own paths and runtime variables.
    if ! source "$foam_rc"; then
        printf 'OpenFOAM: falha ao carregar %s\n' "$foam_rc" >&2
        exit 3
    fi
    printf 'OPENFOAM_BASHRC=%s\n' "$foam_rc"
fi

printf 'OPENFOAM_VERSION=%s\n' "${WM_PROJECT_VERSION:-}"
if [[ $mode == probe ]]; then
    for program in python3 blockMesh checkMesh simpleFoam pimpleFoam mpirun decomposePar reconstructPar topoSet subsetMesh snappyHexMesh refineMesh extrudeMesh \
        surfaceFeatureExtract foamyHexMesh foamyQuadMesh foamToVTK foamToEnsight postProcess; do
        path=$(command -v "$program") || path=
        printf '%s=%s\n' "$program" "${path:-indisponível}"
    done
fi

if [[ ${WM_PROJECT_VERSION#v} != "$target" ]]; then
    printf 'OpenFOAM: v%s não foi localizada ou ativada. Instale a versão selecionada ou informe seu bashrc com --bashrc.\n' "$target" >&2
    exit 3
fi

for program in python3 blockMesh checkMesh; do
    if ! command -v "$program" >/dev/null; then
        printf 'OpenFOAM: executável obrigatório indisponível: %s\n' "$program" >&2
        exit 3
    fi
done

if [[ $mode == probe ]]; then
    exit 0
fi

if [[ $mode == gpu ]]; then
    solver=$(command -v "$1")
    if [[ -z "$solver" || ! -e "$FOAM_LIBBIN/libOpenFOAM.so" ]]; then
        printf 'Perfil GPU sem o executável ou as bibliotecas OpenFOAM.\n' >&2
        exit 4
    fi
    dependencies=$(ldd "$solver" "$FOAM_LIBBIN/libOpenFOAM.so" 2>&1)
    if [[ "$dependencies" == *"not found"* ]] ||
       ! grep -Eq 'lib(cudart|cuda\.so|amdhip64)' <<< "$dependencies"; then
        printf 'A compilação do perfil não expôs bibliotecas CUDA ou HIP carregáveis.\n' >&2
        exit 4
    fi
    if [[ ! -e /dev/dxg && ! -e /dev/nvidiactl && ! -e /dev/kfd ]]; then
        printf 'Nenhum dispositivo GPU acessível nesta distribuição.\n' >&2
        exit 4
    fi
    printf 'Perfil GPU: %s\n' "$solver"
fi

exec python3 "${BASH_SOURCE[0]%/*}/supervise.py" "$@"
