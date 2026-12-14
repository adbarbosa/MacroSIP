#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ $(uname -sm) != "Linux x86_64" ]]; then
    echo "Este script requer Linux x86_64 nativo." >&2
    exit 2
fi
if [[ ${1:-} == --help ]]; then
    echo "Uso: build-linux.sh [--use-prefix PREFIXO]"
    echo "Sem --use-prefix, constrói o PJPROJECT já obtido. MACROSIP_ALSA_PREFIX permite indicar o prefixo de desenvolvimento ALSA."
    exit 0
fi
if [[ $# == 2 && $1 == --use-prefix ]]; then
    # Paths supplied by the caller are relative to the original working directory.
    export MACROSIP_PJ_PREFIX
    MACROSIP_PJ_PREFIX=$(cd -- "$2" && pwd)
elif [[ $# == 0 ]]; then
    args=()
    if [[ -n ${MACROSIP_ALSA_PREFIX:-} ]]; then
        args+=(--alsa-prefix "$MACROSIP_ALSA_PREFIX")
    fi
    # This build writes its own verified installation receipt inside the project.
    export MACROSIP_PJ_PREFIX="$root/.build/pj-install"
    python3 "$root/cmake/build-pj.py" "${args[@]}"
else
    echo "Argumentos inválidos. Consulte --help." >&2
    exit 2
fi
cd -- "$root"
exec cargo build --locked --release -p macrosip-cli
