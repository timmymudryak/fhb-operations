"""Make the n8n runtime key available to its private editor without changing the CLI's settings mode."""
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess
import tempfile

SOURCE = Path("/srv/fhb/system/runtime-state/n8n-data/.n8n/config")
PRIVATE = Path("/run/fhb-editor-native")


def main():
    if os.geteuid() != 0:
        raise PermissionError("Only the service manager may prepare the private editor configuration")
    if subprocess.check_output(["/usr/bin/findmnt", "-n", "-o", "FSTYPE", "-T", "/run"], text=True).strip() != "tmpfs":
        raise RuntimeError("The editor configuration requires memory-only storage")

    owner = pwd.getpwnam("fhb").pw_uid
    # Read as the original CLI owner. Never follow a replaced link, pipe or device.
    os.seteuid(owner)
    try:
        fd = os.open(SOURCE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb", buffering=0) as source:
            info = os.fstat(fd)
            if info.st_uid != owner or not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                raise ValueError("Unexpected source configuration")
            key = json.loads(source.read(4097)).get("encryptionKey")
            if not isinstance(key, str) or not 16 <= len(key) <= 256:
                raise ValueError("Invalid native encryption setting")
    finally:
        os.seteuid(0)

    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    directory = PRIVATE.lstat()
    if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0 or directory.st_mode & 0o077:
        raise PermissionError("The runtime mount directory must be root-private")
    editor = pwd.getpwnam("fhb-editor")
    fd, name = tempfile.mkstemp(dir=PRIVATE)
    try:
        with os.fdopen(fd, "w") as out:
            json.dump({"encryptionKey": key}, out)
            out.flush()
            os.fchown(out.fileno(), editor.pw_uid, editor.pw_gid)
            os.fchmod(out.fileno(), 0o400)
        os.replace(name, PRIVATE / "config")
    finally:
        Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
