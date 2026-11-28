#!/bin/zsh
set -eu
system_dir="${FHB_NUCLEUS_SYSTEM:-$HOME/Library/Application Support/FHB Nucleus}"
exec /usr/bin/python3 -B "$system_dir/manage.py" open --system "$system_dir"
