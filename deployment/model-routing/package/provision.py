"""Emit exactly two observers. No edits to the six n8n definitions or existing units."""
import json
from pathlib import Path
import sys
import hashlib

src = Path(__file__).resolve().parent
p = json.loads((src/'policy.json').read_text())
release = '/opt/fhb-model-route/'+p['version']
state = '/var/lib/fhb-brain/archive/state/'
def make():
    units={}
    for job,c in p['receipt_inputs'].items():
        name='fhb-model-route-'+job
        event=state+c['source']
        note='/srv/fhb/repo/vault/FHB Operations/'+c['note']
        units[name+'.path']=f"""[Unit]
Description=Observe completed {job} count report for the isolated FHB routing pilot
ConditionPathExists=!{release}/OFF
[Path]
PathChanged={event}
Unit={name}.service
[Install]
WantedBy=multi-user.target
"""
        units[name+'.service']=f"""[Unit]
Description=Read only {job} aggregate routing decision with no model access
ConditionPathExists=!{release}/OFF
StartLimitIntervalSec=60
StartLimitBurst=4
[Service]
Type=oneshot
User=fhbingest
Group=fhbingest
UMask=0077
ExecStart=/opt/fhb-brain/venv/bin/python -IsB {release}/route.py {job}
RuntimeDirectory={name}
RuntimeDirectoryMode=0700
StateDirectory=fhb-model-route
StateDirectoryMode=0700
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX
SystemCallFilter=~@network-io
SystemCallErrorNumber=EPERM
IPAddressDeny=any
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectProc=invisible
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
NoNewPrivileges=yes
LockPersonality=yes
RestrictSUIDSGID=yes
RestrictNamespaces=yes
CapabilityBoundingSet=
TemporaryFileSystem=/srv/fhb:ro /var/lib/fhb-brain:ro
InaccessiblePaths=-/etc/fhb -/etc/credstore -/run/credentials -/run/fhb-brain-credentials -/var/lib/fhb-brain-db -/run/fhb-brain-db
BindReadOnlyPaths={event}:/run/{name}/event.json
BindReadOnlyPaths="{note}":/run/{name}/note.md
TasksMax=4
MemoryMax=64M
TimeoutStartSec=12s
LimitCORE=0
Nice=15
"""
    return units
if __name__=='__main__':
    for k,v in make().items():
        dest=src/k
        if dest.exists() and dest.read_text()!=v:raise RuntimeError('different staged definition')
        dest.write_text(v)
