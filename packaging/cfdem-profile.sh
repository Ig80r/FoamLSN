#!/usr/bin/env bash
# OpenFOAM 6 and CFDEM must be sourced in this order in a fresh Bash process.
_foamlsn_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
export WM_CXX_STD=c++14
source "$_foamlsn_root/OpenFOAM-6/etc/bashrc" || return
export CFDEM_VERSION=PUBLIC
export CFDEM_VERBOSE=false
export CFDEM_PROJECT_DIR="$_foamlsn_root/CFDEMcoupling-PUBLIC"
export CFDEM_PROJECT_USER_DIR="$_foamlsn_root/user"
export CFDEM_LIGGGHTS_SRC_DIR="$_foamlsn_root/LIGGGHTS-PUBLIC/src"
export CFDEM_LIGGGHTS_MAKEFILE_NAME=auto
export CFDEM_bashrc="$CFDEM_PROJECT_DIR/src/lagrangian/cfdemParticle/etc/bashrc"
unset _foamlsn_root
source "$CFDEM_bashrc"
