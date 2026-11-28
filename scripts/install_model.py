"""Install FHB's pinned Apple Silicon inference runtime into a new restore."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request

def fetch(url,out,expected):
    digest=hashlib.sha256()
    with urllib.request.urlopen(url,timeout=150) as src,out.open("xb") as dst:
        while True:
            chunk=src.read(1024*1024)
            if not chunk:break
            digest.update(chunk);dst.write(chunk)
    if digest.hexdigest()!=expected:raise ValueError("Download SHA-256 check failed")

def main(base):
    if platform.system()!="Darwin" or platform.machine()!="arm64":raise ValueError("Use the platform instructions in docs/local-ai.md")
    target=base/"local-ai"
    if target.exists():raise ValueError("The inference runtime already exists")
    base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as name:
        t=Path(name);app=t/"local-ai";(app/"model").mkdir(parents=True)
        fetch("https://github.com/ggml-org/llama.cpp/releases/download/b12823/llama-b12823-bin-macos-arm64.tar.gz",t/"engine.tgz","709005367a1fa0e3bc025355a956b8cdb0e9eeea70f70ed9e9c5b1a04fff483a")
        fetch("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf",app/"model/FHB-draft.gguf","6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e")
        unpack=t/"extracted";unpack.mkdir()
        subprocess.run(["tar","-xzf",str(t/"engine.tgz"),"-C",str(unpack)],check=True)
        server=next(unpack.rglob("llama-server"))
        shutil.copytree(server.parent,app/"bin",symlinks=True)
        os.rename(app,target)
    print("Installed verified local AI files in",target)
if __name__=="__main__":main(Path(sys.argv[1]).expanduser().resolve())
