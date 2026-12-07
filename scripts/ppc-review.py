#!/usr/bin/env python3
"""Open the Oracle owner report over an already authorized SSH connection."""
import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets
import subprocess
import sys
import webbrowser

def main():
    args=argparse.ArgumentParser()
    args.add_argument("--host",help="SSH alias for FHB's Oracle server")
    choice=args.parse_args()
    helper=Path.home()/"Library/Caches/FHB Oracle setup/remote.py"
    profile=Path.home()/".ssh/fhb-cloud-desk.json"
    if choice.host:
        ssh=["ssh","--",choice.host]
    elif profile.is_file():
        if profile.is_symlink() or profile.stat().st_mode&0o077:
            args.error("The enrolled private desk profile must be owner-only")
        cfg=json.loads(profile.read_bytes())
        if not re.fullmatch(r"[A-Za-z0-9.-]+",cfg["host"]):
            args.error("Invalid enrolled Oracle host")
        ssh=["ssh","-o","BatchMode=yes","-o","IdentitiesOnly=yes","-o","ConnectTimeout=12",
             "-o","StrictHostKeyChecking=yes","-o","UserKnownHostsFile="+cfg["known_hosts"],"-i",cfg["key"],"opc@"+cfg["host"]]
    elif helper.is_file():
        ssh=[sys.executable,str(helper)]
    else:
        args.error("Specify your existing authenticated Oracle SSH host with --host")
    command="sudo -n -u fhb /usr/bin/python3 -B /srv/fhb/ppc/ppc_owner.py"
    page=subprocess.check_output(ssh+[command])
    if not page.startswith(b"<!doctype html>"):
        raise RuntimeError("Owner view was not returned")
    route="/"+secrets.token_urlsafe(32)
    class Page(BaseHTTPRequestHandler):
        served=False
        def log_message(self,*args):
            pass
        def do_GET(self):
            if self.path!=route:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
            self.end_headers();self.wfile.write(page)
            Page.served=True
    with HTTPServer(("127.0.0.1",0),Page) as server:
        server.timeout=60
        url=f"http://127.0.0.1:{server.server_port}{route}"
        if not webbrowser.open(url):
            print(url)
        server.handle_request()

if __name__=="__main__":
    main()
