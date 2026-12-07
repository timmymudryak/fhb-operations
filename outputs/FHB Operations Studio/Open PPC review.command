#!/bin/zsh
set -eu
checkout_reader="${0:A:h}/../../scripts/ppc-review.py"
if [[ -f "$checkout_reader" ]]; then
  exec /usr/bin/python3 -B "$checkout_reader"
fi
exec /usr/bin/python3 -B "$HOME/Documents/GitHub/fhb-operations/scripts/ppc-review.py"
