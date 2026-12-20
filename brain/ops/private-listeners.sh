#!/bin/bash
# Restrict only new loopback listeners to their service identities.
set -euo pipefail
[[ $(id -u) == 0 ]]
scheduler=$(id -u fhb)
reader=$(id -u fhbread)
[[ $scheduler != 0 && $reader != 0 && $scheduler != "$reader" ]]
if /usr/sbin/nft list table inet fhb_brain_only >/dev/null 2>&1; then exit 1; fi
/usr/sbin/nft -f - <<RULES
table inet fhb_brain_only {
 chain local {
  type filter hook output priority -10; policy accept;
  ip daddr 127.0.0.1 tcp dport 8796 meta skuid != $scheduler reject
  ip daddr 127.0.0.1 tcp dport 18796 meta skuid != $reader reject
 }
}
RULES
