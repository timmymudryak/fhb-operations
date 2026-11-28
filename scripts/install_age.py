"""Install the verified age encryption tools for this machine."""
from pathlib import Path
import hashlib
import io
import platform
import sys
import tarfile
import urllib.request

DIGESTS={
 "darwin-arm64":"e2020b073c44f692685a24d6abc378817eb81ffaaf49fd0531ef8565f767f2f5",
 "darwin-amd64":"1d1e4bc66e1427edad7739ae7616157de0e79db8b6d2a1497d7d9925fb06a539",
 "linux-arm64":"6b8dc4333c53a5a57c9e5834e3a48f92605d7154014cd07269ff3327db5d37f4",
 "linux-amd64":"cbe24006683f8eb669266162894b9a522a1af52f2665fbc63a4bb032ed26ac10"}

def install(dest):
    arch={"x86_64":"amd64","aarch64":"arm64"}.get(platform.machine(),platform.machine())
    target=platform.system().lower()+"-"+arch
    url="https://github.com/FiloSottile/age/releases/download/v1.3.2/age-v1.3.2-"+target+".tar.gz"
    blob=urllib.request.urlopen(url,timeout=60).read()
    if hashlib.sha256(blob).hexdigest()!=DIGESTS[target]:raise ValueError("age archive did not pass its SHA-256 check")
    dest.mkdir(parents=True,exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
        for name in ("age","age-keygen"):
            member=next(m for m in tar if m.isfile() and Path(m.name).name==name)
            path=dest/name;path.write_bytes(tar.extractfile(member).read());path.chmod(0o755)
    return dest
if __name__=="__main__":print(install(Path(sys.argv[1]).resolve()))
