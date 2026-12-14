#!/usr/bin/env bash
set -euo pipefail

version=${1:-}
case "$version" in
    2606|2512) ;;
    *) echo "Versão do OpenFOAM inválida." >&2; exit 2 ;;
esac

report_failure() {
    local code=$?
    if ((code != 0)); then
        printf '\nA instalação do OpenFOAM falhou (código %s).\n' "$code" >&2
        if [[ -t 0 ]]; then
            read -r -p 'Pressione Enter para voltar ao instalador do FoamStudio. ' _ || true
        fi
    fi
}
trap report_failure EXIT

if ! command -v apt-get >/dev/null; then
    echo "A instalação automática do OpenFOAM requer uma distribuição Debian ou Ubuntu." >&2
    exit 3
fi
admin=()
if (( EUID != 0 )); then
    admin=(sudo)
    sudo -v
fi

package="openfoam$version"
"${admin[@]}" apt-get update
if ! LC_ALL=C apt-cache policy "$package" | grep -E 'Candidate: [0-9]' >/dev/null; then
    "${admin[@]}" apt-get install -y ca-certificates curl
    repo_script=$(mktemp)
    curl --fail --silent --show-error --location --proto '=https' \
        https://dl.openfoam.com/add-debian-repo.sh -o "$repo_script"
    if ! "${admin[@]}" bash "$repo_script"; then
        rm -f -- "$repo_script"
        exit 4
    fi
    rm -f -- "$repo_script"
    "${admin[@]}" apt-get update
fi
"${admin[@]}" apt-get install -y "$package" python3
