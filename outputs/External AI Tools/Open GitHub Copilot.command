#!/bin/zsh
export PATH="$HOME/.local/bin:$PATH"
cd -- "${0:A:h}" || exit 1
exec "$HOME/.local/bin/copilot"
