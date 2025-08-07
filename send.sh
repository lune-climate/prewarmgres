#!/usr/bin/env bash
set -euo pipefail

rm -rf .venv .mypy_cache
wormhole send ../prewarmgres
