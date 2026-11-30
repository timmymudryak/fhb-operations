"""Start the restored Linux team service behind a private HTTPS listener in the hosted recovery drill."""
from contextlib import closing
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import time
from urllib.parse import parse_qs, urlsplit

from manage import issue
from team_host import config, write_config


SERVICE = "fhb-nucleus.service"
ROOT = Path("/var/lib/fhb-nucleus")
UNIT = Path("/etc/systemd/system") / SERVICE


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_team_host(system):
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and (system / ".disposable-operator-copy").is_file(), "Use a disposable GitHub-hosted recovery runner.")
    require(not ROOT.exists() and not UNIT.exists() and not Path(str(UNIT) + ".d").exists()
            and not Path("/etc/fhb-nucleus").exists(), "This machine already has a Nucleus configuration.")
    try:
        pwd.getpwnam("fhb-nucleus")
    except KeyError:
        pass
    else:
        raise ValueError("This machine already has a Nucleus service account.")
    node = shutil.which("node")
    nginx = shutil.which("nginx")
    require(node and nginx, "Node and nginx are required for the HTTPS team check.")
    with sqlite3.connect(system / "nucleus.sqlite") as db:
        people = [json.loads(row[0]) for row in db.execute("SELECT body FROM records WHERE entity='User'")]
    joined = [u for u in people if not u.get("status_pending_deletion")]
    tickets = [(u, issue(system, u["email"])) for u in joined]
    require(tickets and any(u["role"] == "admin" for u in joined), "The recovery has no joined administrator.")
    roster = json.loads((system / "roster.json").read_text())
    active = {u["email"].casefold() for u in joined}
    pending = [u for u in roster["invitations"] if u["email"].casefold() not in active]
    for invitation in pending:
        try:
            issue(system, invitation["email"])
        except ValueError:
            continue
        raise ValueError("An invitation-only profile was issued a ticket.")

    def sudo(*args):
        subprocess.run(["sudo", "-n", *args], check=True, stdout=subprocess.DEVNULL)

    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        cert, key = work / "host.crt", work / "host.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
                        "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert],
                       check=True, capture_output=True)
        with socket.socket() as port_probe:
            port_probe.bind(("127.0.0.1", 0))
            port = port_probe.getsockname()[1]
        origin = f"https://127.0.0.1:{port}"
        prepared = work / "configuration"
        write_config(prepared, config("127.0.0.1", node, cert, key, port, loopback=True))
        nginx_conf = work / "nginx-root.conf"
        nginx_conf.write_text(f"""daemon off;
error_log stderr warn;
pid "{work}/nginx.pid";
events {{ worker_connections 64; }}
http {{
    client_body_temp_path "{work}/body";
    proxy_temp_path "{work}/proxy";
    fastcgi_temp_path "{work}/fastcgi";
    uwsgi_temp_path "{work}/uwsgi";
    scgi_temp_path "{work}/scgi";
    include "{prepared}/fhb-nucleus.conf";
}}
""")
        subprocess.run([nginx, "-t", "-p", work, "-c", nginx_conf], check=True, capture_output=True)
        ctx = ssl.create_default_context(cafile=cert)

        def request(path, status, data=None, cookie=None):
            headers = {"Origin": origin}
            if cookie:
                headers["Cookie"] = cookie
            if data is not None:
                headers["Content-Type"] = "application/json"
            with closing(HTTPSConnection("127.0.0.1", port, context=ctx, timeout=10)) as client:
                client.request("GET" if data is None else "POST", path,
                               body=json.dumps(data) if data is not None else None, headers=headers)
                response = client.getresponse()
                raw = response.read()
                require(response.status == status, f"Team host {path} expected {status}, received {response.status}.")
                body = json.loads(raw) if raw and response.getheader("Content-Type", "").startswith("application/json") else None
                return body, response.headers

        def ready():
            for _ in range(80):
                try:
                    return request("/healthz", 200)[0]["instance"]
                except (OSError, ValueError):
                    time.sleep(.15)
            raise RuntimeError("The team application did not become ready through HTTPS.")

        # This configuration and account exist only on the disposable hosted runner.
        sudo("useradd", "--system", "--user-group", "--no-create-home", "--shell", "/usr/sbin/nologin", "fhb-nucleus")
        try:
            sudo("install", "-d", "-m", "0700", "-o", "fhb-nucleus", "-g", "fhb-nucleus", ROOT)
            sudo("cp", "-a", "--reflink=auto", system, ROOT / "system")
            sudo("chown", "-R", "fhb-nucleus:fhb-nucleus", ROOT / "system")
            sudo("install", "-m", "0644", prepared / SERVICE, UNIT)
            dropin = Path(str(UNIT) + ".d")
            sudo("install", "-d", dropin)
            fixture = work / "drill.conf"
            fixture.write_text("[Service]\nIPAddressDeny=any\nIPAddressAllow=localhost\n"
                               "Environment=FHB_NUCLEUS_GOOGLE_CLIENT_ID=staging-client\n"
                               "Environment=FHB_NUCLEUS_GOOGLE_CLIENT_SECRET=staging-only\n")
            sudo("install", "-m", "0644", fixture, dropin / "drill.conf")
            sudo("systemd-analyze", "verify", UNIT)
            sudo("systemctl", "daemon-reload")
            sudo("systemctl", "start", SERVICE)
            proxy = subprocess.Popen([nginx, "-p", work, "-c", nginx_conf], stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
            try:
                instance = ready()
                require(instance, "Missing installation identity.")
                request("/local/me", 401)
                options, _ = request("/auth/options", 200)
                require(options.get("google"), "The configured sign-in option is missing.")
                _, login = request("/auth/google", 302)
                target = urlsplit(login["Location"])
                query = parse_qs(target.query)
                require(target.hostname == "accounts.google.com" and query.get("redirect_uri") == [origin + "/auth/google/callback"]
                        and query.get("code_challenge_method") == ["S256"], "Google sign-in used the wrong callback.")
                admin_session = None
                for person, ticket in tickets:
                    _, response = request("/local/exchange", 200, {"ticket": ticket})
                    jar = SimpleCookie(response["Set-Cookie"])
                    session = jar["fhb_session"]
                    require(session["secure"] and session["httponly"] and session["samesite"] == "Strict",
                            "The team session cookie did not have the configured HTTPS settings.")
                    cookie = session.OutputString(attrs=[])
                    me, _ = request("/local/me", 200, cookie=cookie)
                    require(me["id"] == person["id"], "A team sign-in resolved to the wrong profile.")
                    is_admin = person["role"] == "admin"
                    request("/local/operations?desk=sourceaudit", 200 if is_admin else 403, cookie=cookie)
                    if is_admin:
                        admin_session = cookie
                signed, _ = request("/local/operations?desk=signed", 200, cookie=admin_session)
                require(signed.get("run") and "Signed deal" in signed["markdown"], "The restored owner desk is missing.")
                sudo("systemctl", "restart", SERVICE)
                require(ready() == instance, "The installation identity changed after restarting.")
                resumed, _ = request("/local/operations?desk=signed", 200, cookie=admin_session)
                require(resumed.get("run") == signed["run"], "Restart lost the signed-deal handoff.")
                request("/local/logout", 200, {}, admin_session)
                request("/local/me", 401, cookie=admin_session)
            finally:
                proxy.terminate()
                proxy.wait(timeout=10)
        finally:
            subprocess.run(["sudo", "-n", "systemctl", "stop", SERVICE], capture_output=True)
            sudo("rm", "-f", UNIT, Path(str(UNIT) + ".d/drill.conf"))
            if Path(str(UNIT) + ".d").exists():
                sudo("rmdir", str(UNIT) + ".d")
            sudo("systemctl", "daemon-reload")
            sudo("rm", "-rf", ROOT)
            sudo("userdel", "fhb-nucleus")
    return (f"Linux service and nginx over HTTPS: {len(joined)} joined profiles verified, {len(pending)} "
            "invitation-only profiles excluded, owner desk and session survived restart, sign-out verified. "
            "Google authorization redirect verified with a staging client.")
