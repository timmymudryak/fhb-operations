"""Open Tim's private Oracle editors over an authenticated client-only SSH tunnel."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
from urllib.request import urlopen
import webbrowser

VAULT = "https://github.com/timmymudryak/fhb-operations/tree/main/vault/FHB%20Operations"
PORTS = {"n8n": (15783, 5783), "nucleus": (15797, 5797)}


def open_editor(app):
    if app == "vault":
        webbrowser.open(VAULT)
        return
    profile = Path.home()/".ssh/fhb-cloud-desk.json"
    if profile.is_symlink() or profile.stat().st_mode & 0o077:
        raise ValueError("Use the private FHB SSH connection profile")
    cfg = json.loads(profile.read_bytes())
    if not re.fullmatch(r"[A-Za-z0-9.-]+", cfg["host"]):
        raise ValueError("Invalid Oracle host")
    base = ["ssh","-o","BatchMode=yes","-o","IdentitiesOnly=yes","-o","ConnectTimeout=12",
            "-o","StrictHostKeyChecking=yes","-o","UserKnownHostsFile="+cfg["known_hosts"],"-i",cfg["key"]]
    host = "opc@" + cfg["host"]
    local, remote = PORTS[app]
    ident = hashlib.sha256((host+":"+str(local)).encode()).hexdigest()[:16]
    socket = Path.home()/".ssh"/("fhb-desk-"+ident)
    args = base + ["-S",str(socket)]
    if subprocess.run(args+["-O","check",host],capture_output=True).returncode:
        subprocess.run(args+["-fNTM","-o","ExitOnForwardFailure=yes","-o","ServerAliveInterval=30",
                             "-L",f"127.0.0.1:{local}:127.0.0.1:{remote}",host],check=True)
    origin = "http://127.0.0.1:"+str(local)
    if app == "n8n":
        print("Opening the private Oracle editor. A cold start can take several minutes.", flush=True)
        subprocess.run(args+[host, "sudo -n /usr/bin/systemctl start fhb-desk-editor.service"],
                       check=True, timeout=17*60)
        with urlopen(origin+"/healthz/readiness",timeout=30) as f:
            if json.load(f).get("status") != "ok":
                raise RuntimeError("The cloud n8n editor is starting")
        webbrowser.open(origin+"/home/workflows")
        return
    root = "/var/lib/fhb-nucleus/system"
    expected = subprocess.check_output(args+[host,"sudo -u fhb-nucleus cat "+root+"/instance.id"],text=True).strip()
    with urlopen(origin+"/healthz",timeout=10) as f:
        if json.load(f).get("instance") != expected or not expected:
            raise RuntimeError("The browser port does not reach the expected Nucleus installation")
    command = ["sudo","-u","fhb-nucleus","env","FHB_NUCLEUS_ORIGIN="+origin,
               "python3","-B",root+"/manage.py","issue","--system",root,"--email","tim@fasthomesell.com"]
    url = subprocess.check_output(args+[host,shlex.join(command)],text=True).strip()
    if not re.fullmatch(re.escape(origin)+r"/#fhb_ticket=[A-Za-z0-9_-]{35,100}",url):
        raise RuntimeError("The cloud did not return a valid short-lived sign-in")
    webbrowser.open(url)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("editor",choices=("vault","n8n","nucleus"))
    open_editor(parser.parse_args().editor)
