#!/usr/bin/env bash
# FoamLSN 0.22.6 — instalação completa para Ubuntu 24.04 x86_64
set -euo pipefail
version=0.22.6
bundle="FoamLSN-$version-Linux-x86_64.run"
digest=544eef34cfd2cc264096db1d2248bd4e20dc37eae2a1e1c573366f6a76a314df
if [[ ${1:-} == --help ]]; then
    echo "Uso: bash $0 [--check] (sem sudo)"
    echo "Instala FoamLSN, OpenFOAM v2606, OpenFOAM 6 para CFDEM, LIGGGHTS e CFDEM."
    echo "Use --check para verificar sem instalar. FOAMLSN_BUILD_JOBS controla a compilação (padrão 2)."
    exit 0
fi
if (( $# > 1 )) || [[ $# == 1 && $1 != --check ]]; then echo "Opção inválida. Use --help." >&2; exit 2; fi
if (( EUID == 0 )); then echo "Execute como usuário normal, sem sudo." >&2; exit 2; fi
if [[ $(uname -sm) != 'Linux x86_64' ]] || ! command -v apt-get >/dev/null ||
   ! dpkg --compare-versions "$(getconf GNU_LIBC_VERSION | cut -d' ' -f2)" ge 2.39; then
    echo "Requer Linux x86_64 com apt e glibc 2.39+ (Ubuntu 24.04 recomendado)." >&2
    exit 2
fi
app="${XDG_DATA_HOME:-$HOME/.local/share}/foamlsn/app"
if [[ ! -x $app/bin/foamlsn && -x /opt/foamlsn/bin/foamlsn ]]; then app=/opt/foamlsn; fi
probe_cfd() {
    local report
    report=$(bash "$app/foamstudio/bridge.sh" probe 2606 auto) || return 1
    if grep -E '^(simpleFoam|pimpleFoam|mpirun)=indisponível$' <<< "$report"; then return 1; fi
    echo 'OpenFOAM v2606 OK'
}
verify() {
    local failed=0
    "$app/bin/foamlsn" --version || failed=1
    probe_cfd || { echo 'OpenFOAM v2606 incompleto.' >&2; failed=1; }
    bash "$app/install_cfdem.sh" --locate || { echo 'Perfil OpenFOAM 6 + LIGGGHTS + CFDEM indisponível.' >&2; failed=1; }
    return "$failed"
}
if [[ ${1:-} == --check ]]; then verify; exit; fi
phase='dependências'
trap 'echo "Falha em $phase. Corrija o erro e execute novamente." >&2' ERR
echo '[1/5] Instalando dependências do sistema'
sudo -v
sudo apt-get update
sudo apt-get install -y ca-certificates curl python3 python3-tk git build-essential flex bison libfl-dev \
    zlib1g-dev libreadline-dev libncurses-dev openmpi-bin libopenmpi-dev util-linux gmsh
export FOAMLSN_PYTHON=/usr/bin/python3
"$FOAMLSN_PYTHON" -c 'import sys, tkinter; sys.exit(0 if sys.version_info >= (3,12) else "Requer Python 3.12+")'
phase=FoamLSN
echo '[2/5] Verificando o FoamLSN'
if [[ ! -x $app/bin/foamlsn ]]; then
    tmp=$(mktemp -d)
    trap 'rm -f -- "$tmp/$bundle"; rmdir -- "$tmp"' EXIT
    local_bundle="$(dirname -- "$0")/$bundle"
    if [[ -f $local_bundle ]]; then
        cp -- "$local_bundle" "$tmp/$bundle"
    else
        curl -fSL --retry 3 --proto '=https' "https://github.com/Ig80r/FoamLSN/releases/download/v$version/$bundle" -o "$tmp/$bundle"
    fi
    printf '%s  %s\n' "$digest" "$tmp/$bundle" | sha256sum -c -
    sh "$tmp/$bundle"
fi
"$app/bin/foamlsn" --version
phase='OpenFOAM v2606'
echo '[3/5] Configurando OpenFOAM v2606 para CFD'
if ! probe_cfd >/dev/null 2>&1; then bash "$app/install_openfoam.sh" 2606; fi
probe_cfd
phase='OpenFOAM 6, LIGGGHTS e CFDEM'
echo '[4/5] Preparando CFD–DEM. A primeira compilação pode levar horas.'
bash "$app/install_cfdem.sh"
phase='verificação final'
echo '[5/5] Verificando os ambientes'
verify
echo 'Instalação concluída. Abra o FoamLSN pelo menu de aplicativos.'
