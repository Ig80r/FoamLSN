#!/usr/bin/env bash
set -eo pipefail
jobs=${FOAMLSN_BUILD_JOBS:-2}
if [[ ! $jobs =~ ^[1-9][0-9]*$ ]]; then
    echo "FOAMLSN_BUILD_JOBS deve ser um inteiro positivo." >&2
    exit 2
fi

driver=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/foamstudio/cfdem_smoke.sh
profile_template=$(dirname -- "$driver")/../cfdem-profile.sh
root="$HOME/.local/share/foamlsn/cfdem-6"
profile="$root/foamlsn-cfdem6.sh"
manual="$HOME/OpenFOAM-CFDEM/foamlsn-cfdem6.sh"

find_profile() {
    local candidate
    for candidate in "$profile" "$manual"; do
        if [[ -r $candidate ]] && bash "$driver" probe "$candidate" >/dev/null 2>&1; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

if [[ ${1:-} == --locate ]]; then
    find_profile
    exit
fi

if existing=$(find_profile); then
    printf 'Reutilizando o perfil CFD–DEM em %s\n' "$existing"
    exit 0
fi

if ! command -v apt-get >/dev/null; then
    echo 'A instalação automática do CFD–DEM requer Ubuntu (nativo ou WSL).' >&2
    exit 2
fi
if (( EUID == 0 )); then
    echo 'Execute a instalação com o usuário padrão do Ubuntu.' >&2
    exit 2
fi
mkdir -p -- "$root"
exec 9>"$root/install.lock"
flock -x 9
if find_profile >/dev/null; then
    exit 0
fi

exec > >(tee -a "$root/install.log") 2>&1
phase='dependências do Ubuntu'
trap 'rc=$?; if ((rc)); then printf "\nFalha em %s (código %s). Log em %s/install.log\n" "$phase" "$rc" "$root"; fi' EXIT
echo "Instalando CFD–DEM em $root. A primeira compilação pode demorar."
# A retry should reuse installed prerequisites without prompting for sudo again.
packages=(ca-certificates git build-essential flex bison libfl-dev zlib1g-dev libreadline-dev
          libncurses-dev openmpi-bin libopenmpi-dev python3)
missing=()
for package in "${packages[@]}"; do
    if [[ $(dpkg-query -W -f='${db:Status-Status}' "$package" 2>/dev/null || true) != installed ]]; then
        missing+=("$package")
    fi
done
if ((${#missing[@]})); then
    sudo -v
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends "${packages[@]}"
fi

checkout() {
    local name=$1 repo=$2 commit=$3 dest="$root/$1"
    if [[ ! -d $dest/.git ]]; then
        git init -q "$dest"
        git -C "$dest" remote add origin "$repo"
    fi
    if ! git -C "$dest" cat-file -e "$commit^{commit}" 2>/dev/null; then
        git -C "$dest" -c core.autocrlf=false fetch --depth 1 origin "$commit"
    fi
    if [[ $(git -C "$dest" rev-parse --verify HEAD 2>/dev/null || true) != "$commit" ]]; then
        git -C "$dest" -c core.autocrlf=false checkout --detach "$commit"
    fi
}

phase='download do código-fonte'
checkout OpenFOAM-6 https://github.com/OpenFOAM/OpenFOAM-6.git af7d7f427be78e9b9beb6aceca8fe7d5d4636876
checkout LIGGGHTS-PUBLIC https://github.com/CFDEMproject/LIGGGHTS-PUBLIC.git 7c32dc4e5ef4c7d5d0a7abcc4d3dd65c450de17d
checkout CFDEMcoupling-PUBLIC https://github.com/CFDEMproject/CFDEMcoupling-PUBLIC.git abedb0712debed5c055be5aa7262fef62fcf3a62
mkdir -p "$root/user"
cp -- "$profile_template" "$profile"

phase='compilação do LIGGGHTS'
(
    cd "$root/LIGGGHTS-PUBLIC/src"
    if [[ ! -s libliggghts.so ]]; then
        # Open MPI's wrapper provides the MPI libraries for this build.
        sed -i 's/return static_cast< std::ostringstream .*\.str();/return std::to_string(a);/' utils.h
        sed -i 's/->numneigh > 0/->numneigh != nullptr/' finish.cpp
        sed -e '1,10d' -e 's/^USE_VTK *=.*/USE_VTK = "OFF"/' \
            -e 's/^USE_SUPERQUADRICS *=.*/USE_SUPERQUADRICS = "OFF"/' \
            MAKE/Makefile.user_default > MAKE/Makefile.user
        # This pinned LIGGGHTS revision leaves mesh/vtk unguarded even with
        # USE_VTK=OFF. Match the guards used by its other optional VTK dumps.
        python3 - <<'PY'
from pathlib import Path
marker = "// FOAMLSN_OPTIONAL_VTK"
for name in ("dump_mesh_vtk.cpp", "dump_mesh_vtk.h"):
    path = Path(name)
    data = path.read_text()
    if marker not in data:
        path.write_text(f"#ifdef LAMMPS_VTK {marker}\n" + data + "\n#endif // LAMMPS_VTK\n")
PY
        make makeshlib
        # The shared-library target omits the contact-model generation step.
        sh Make.sh models
        make -j "$jobs" -f Makefile.shlib auto MPI_TYPE=OpenMPI "MPI_LIB=$(mpicxx --showme:libdirs | cut -d' ' -f1)" \
            'MPI_CCFLAGS_USR=-O2 -Wno-unused-result'
        test -s libliggghts.so
    fi
)

phase='compilação do OpenFOAM 6'
set --
# The pinned Foundation 6 rules hard-code C++11; GCC 13 on Ubuntu 24.04
# requires the C++14 build recommended by CFDEM's compatibility update.
sed -i 's/-std=c++11/-std=c++14/g' "$root/OpenFOAM-6/wmake/rules/linux64Gcc/c++"
export WM_CXX_STD=c++14
source "$profile"
export WM_NCOMPPROCS="$jobs"
cd "$WM_PROJECT_DIR"
make -C wmake/src
(
    cd src
    Pstream/Allwmake libso
    OSspecific/POSIX/Allwmake libo
    for library in OpenFOAM fileFormats surfMesh triSurface meshTools; do
        wmake libso "$library"
    done
    dummyThirdParty/Allwmake libso
    for library in finiteVolume lagrangian/basic genericPatchFields conversion mesh/extrudeModel \
        mesh/blockMesh dynamicMesh sampling dynamicFvMesh; do
        wmake libso "$library"
    done
    wmake libso parallel/decompose/decompositionMethods
    wmake libso parallel/decompose/decompose
    wmake libso parallel/reconstruct/reconstruct
    wmake libso regionModels/regionModel
    for library in twoPhaseMixture incompressible compressible; do
        wmake libso "transportModels/$library"
    done
    # This is the dependency chain for the incompressible CFDEM library.
    for library in specie solidSpecie thermophysicalProperties basic reactionThermo SLGThermo solidThermo radiation; do
        wmake libso "thermophysicalModels/$library"
    done
    for library in turbulenceModels incompressible compressible; do
        wmake libso "TurbulenceModels/$library"
    done
    wmake libso fvOptions
)
for utility in mesh/generation/blockMesh mesh/manipulation/checkMesh \
    parallelProcessing/decomposePar parallelProcessing/reconstructPar; do
    wmake "$WM_PROJECT_DIR/applications/utilities/$utility"
done

phase='compilação do CFDEM'
mkdir -p "$CFDEM_LIB_DIR" "$CFDEM_APP_DIR"
wmake libso "$CFDEM_SRC_DIR/lagrangian/cfdemParticle"
wmake "$CFDEM_SOLVER_DIR/cfdemSolverPiso"
bash "$driver" probe "$profile"
printf 'Perfil CFD–DEM instalado em %s\n' "$profile"
