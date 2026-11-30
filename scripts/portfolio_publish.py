"""Publish two complete dated Leo profile captures through the private n8n portfolio workflow."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))
from paths import EXCHANGE, STATE, vault
from run import lock, render, save_json, utc


def input_packet(base, batch, prepared=None):
    def load(part):
        path = base.with_name(base.stem + "-portfolio-" + part + ".json")
        return json.loads(path.read_text())
    leads, contacts, roster = load("leads"), load("contacts"), load("users")
    for kind, evidence in (("leads", leads), ("contacts", contacts)):
        if evidence["kind"] != kind or evidence["changedPerPass"][-1:] != [0] or not evidence["profiles"]:
            raise ValueError(f"The {kind} census is incomplete")
    return {"batch": batch, "prepared": prepared or utc(), "portfolio": {"schema": 1, "capture": base.stem,
            "leads": leads, "contacts": contacts, "roster": roster["users"], "rosterAt": roster["read"]}}


def publish(base):
    with lock():
        packet = input_packet(base, uuid4().hex)
        source = json.dumps(packet["portfolio"], sort_keys=True, separators=(",", ":")).encode()
        source_sha = hashlib.sha256(source).hexdigest()
        save_json(EXCHANGE / "input/portfolio.json", packet)
        output = vault() / "FHB Operations/Reports"
        hashes = render(["portfolio"], packet["batch"], output)
        save_json(STATE / "receipts" / (packet["batch"] + ".json"),
                  {"run": packet["batch"], "time": utc(), "action": "portfolio", "source": "Saved complete Leo profile inventory",
                   "capture": base.stem, "source_sha256": source_sha, "reports": {"portfolio": hashes["portfolio"]}})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path, help="Dated business inventory capture, next to both completed profile scans")
    args = parser.parse_args()
    publish(args.capture.resolve())
