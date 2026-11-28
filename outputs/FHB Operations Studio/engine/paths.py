from pathlib import Path
import json
import os
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FOUNDATION = Path(os.environ.get("FHB_FOUNDATION", ROOT.parent / "FHB Data Foundation")).resolve()
RUNTIME = Path(os.environ.get("FHB_RUNTIME", Path.home() / "Library/Application Support/FHB Tools")).resolve()
STATE = RUNTIME / "operations"
EXCHANGE = Path(os.environ.get("FHB_EXCHANGE", Path.home() / ".n8n-files/fhb-operations")).resolve()

def vault():
    if os.environ.get("FHB_VAULT"):
        return Path(os.environ["FHB_VAULT"]).resolve(strict=True)
    settings = Path.home() / "Library/Application Support/obsidian/obsidian.json"
    matches = [Path(v["path"]) for v in json.loads(settings.read_text())["vaults"].values()
               if Path(v["path"]).name == "YIMMY FHB3M" and Path(v["path"]).is_dir()]
    if len(matches) != 1:
        raise ValueError("The registered YIMMY FHB3M vault could not be uniquely located.")
    return matches[0]

def atomic(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
        try:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
