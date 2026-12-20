#!/usr/bin/env bash
# Owner-only outbound connection. No shell arguments contain secrets.
set -Eeuo pipefail
umask 077
export PATH=/usr/local/bin:/usr/bin:/bin
base=/opt/fhb-brain
client=$base/tunnel-client
[[ $(id -un) == fhbread ]] || exit 77
[[ -n ${BRAIN_DSN:-} && $BRAIN_DSN == 'host=/run/fhb-brain-db dbname=fhb_brain user=fhbread' ]] || exit 78
if [[ $1 == reader ]]; then
    # Fresh environment. Do not forward tunnel tokens or access to n8n.
    exec /usr/bin/env -i PATH=/usr/bin:/bin BRAIN_DSN="$BRAIN_DSN" \
       "$base/venv/bin/python" -B -s "$base/reader.py"
fi
[[ -r $CREDENTIALS_DIRECTORY/control-key ]] || exit 78
CONTROL_PLANE_API_KEY=$(<"$CREDENTIALS_DIRECTORY/control-key")
[[ -n $CONTROL_PLANE_API_KEY ]] || exit 78
export CONTROL_PLANE_API_KEY
export HOME=/var/lib/fhb-brain-link
case "$1" in
 init)
    [[ $BRAIN_TUNNEL_ID =~ ^tunnel_[a-zA-Z0-9_-]{10,120}$ ]] || exit 78
    [[ ! -e $HOME/enrolled ]] || exit 73
    "$client" init --health-listen-addr 127.0.0.1:18796 --sample sample_mcp_stdio_local --profile fhb-brain \
         --tunnel-id "$BRAIN_TUNNEL_ID" --mcp-command "/bin/bash /opt/fhb-brain/ops/tunnel.sh reader"
    printf '%s\n' "$BRAIN_TUNNEL_ID" > "$HOME/enrolled"
    ;;
 doctor|run)
    [[ -f $HOME/enrolled && $(<"$HOME/enrolled") == "$BRAIN_TUNNEL_ID" ]] || exit 78
    exec "$client" "$1" --profile fhb-brain
    ;;
 *)exit 64;;
esac
