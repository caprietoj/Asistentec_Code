#!/bin/bash
# Abre la app con lo que ya hay dentro de esta carpeta, sin necesitar npm en el sistema.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
exec ./node_modules/electron/dist/electron . "$@"
