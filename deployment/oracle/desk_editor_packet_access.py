"""Restore native editor access to approved packets after their owner's atomic replacements.

Install root-owned; execute as fhb. Operates only on already-open, owned, regular packet files.
"""
import json
import os
from pathlib import Path
import pwd
import stat
import subprocess

EXCHANGE = Path("/srv/fhb/system/exchange")
INPUT = {"ai", "deals", "finance", "handoffs", "health", "marketing", "portfolio",
         "signed-draft", "sourceaudit", "tasks", "training"}
OUTPUT = {s+".md" for s in INPUT} | {"signed-owner-desk.json"}
EDITOR = "fhb-editor"


def restore(directory, names, writable):
    permitted = "rw-" if writable else "r--"
    count = 0
    directory_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in sorted(names):
            try:
                fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory_fd)
            except FileNotFoundError:
                continue
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                    continue
                # A root-owned service installs this program. The packet producer only
                # grants rights to its own pinned file descriptor, never a replaced pathname.
                ref = "/proc/self/fd/"+str(fd)
                acl = subprocess.check_output(["/usr/bin/getfacl","-cp",ref],pass_fds=(fd,),text=True)
                lines = {line.strip() for line in acl.splitlines()}
                if "user:"+EDITOR+":"+permitted in lines:
                    continue
                subprocess.run(["/usr/bin/setfacl","-m","u:"+EDITOR+":"+permitted,ref],
                               pass_fds=(fd,),check=True)
                count += 1
            finally:
                os.close(fd)
    finally:
        os.close(directory_fd)
    return count


if __name__ == "__main__":
    if pwd.getpwuid(os.geteuid()).pw_name != "fhb":
        raise PermissionError("Run under the existing packet owner")
    n = restore(EXCHANGE/"input",{s+".json" for s in INPUT}, False)
    n += restore(EXCHANGE/"out",OUTPUT,True)
    print(json.dumps({"native_packet_permissions_refreshed":n}))
