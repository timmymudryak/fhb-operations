"""Prepare the Nucleus Linux service and HTTPS configuration for an operator."""
import argparse
import os
from pathlib import Path
import re


TEMPLATES = Path(__file__).resolve().parent / "team-host"


def config(host, node, certificate, key, port=443, loopback=False):
    host = host.lower()
    labels = host.split(".")
    if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels):
        raise ValueError("Use the hostname alone, without a scheme, path or port.")
    if not 1 <= port <= 65535:
        raise ValueError("The HTTPS port must be between 1 and 65535.")
    for path in (node, certificate, key):
        if not re.fullmatch(r"/[A-Za-z0-9/_.+-]+", str(path)) or ".." in Path(path).parts:
            raise ValueError("Use absolute Linux paths without spaces or parent directory references.")
    origin = "https://" + host + ("" if port == 443 else f":{port}")
    fields = {"ORIGIN": origin, "HOST": host, "NODE": str(node), "CERT": str(certificate),
              "KEY": str(key), "LISTEN": ("127.0.0.1:" if loopback else "") + str(port)}
    result = {}
    for filename in ("fhb-nucleus.service", "fhb-nucleus.conf"):
        template = (TEMPLATES / (filename + ".in")).read_text()
        result[filename] = re.sub(r"@([A-Z]+)@", lambda match: fields[match[1]], template)
    return result


def write_config(output, files):
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, contents in files.items():
        with (output / name).open("x") as stream:
            stream.write(contents)


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--certificate", required=True, type=Path)
    parser.add_argument("--key", required=True, type=Path)
    parser.add_argument("--port", type=int, default=443)
    parser.add_argument("--loopback", action="store_true", help="Only accept HTTPS from this computer.")
    parser.add_argument("--output", required=True, type=Path, help="A new folder for the two configuration files.")
    args = parser.parse_args()
    write_config(args.output, config(args.host, args.node, args.certificate, args.key, args.port, args.loopback))
