#!/bin/sh
GENSMBIOS_AUTO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
cd "$GENSMBIOS_AUTO_DIR" || exit 1
exec python3 -m gensmbios_auto "$@"
