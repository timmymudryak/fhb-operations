"""Rebuild six reports against a verified private checkpoint and publish only approved counts."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))

RENDER = """
const fs = require('fs');
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const run = new Function('$input', input.code);
const result = run({first: () => ({json: {packet: input.packet}})});
process.stdout.write(result[0].json.markdown);
"""


def check(snapshot, summary=None):
    os.environ["FHB_FOUNDATION"] = str(snapshot / "foundation")
    os.environ["FHB_VAULT"] = str(snapshot / "vault")
    from prepare import packet
    from flows import REPORTS
    from checkpoint_summary import render

    leo = json.loads((snapshot / "runtime/sources/leo.json").read_text())
    checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
    inventory=snapshot/"vault/FHB Operations/Reports/Business inventory.md"
    if inventory.is_file():
        from business_inventory import render as render_inventory
        import re
        note=inventory.read_text()
        match=re.match(r"^<!-- fhb-inventory ([0-9TZ-]+) -->",note)
        if not match:raise ValueError("The private business inventory is missing its capture identifier")
        capture=snapshot/"foundation/evidence/business-inventory"/(match[1]+".json")
        second_line=note.splitlines()[1] if len(note.splitlines())>1 else ""
        edition_match=re.fullmatch(r"<!-- inventory-edition (\d+) -->",second_line)
        edition=int(edition_match[1]) if edition_match else 1
        if render_inventory(capture,edition=edition)!=note:raise ValueError("The recovered business inventory differs from its evidence")
        if edition >= 13:
            from funded_sources import render as render_funded
            def read_evidence(suffix):
                return json.loads(capture.with_name(capture.stem + suffix + ".json").read_text())
            saved_sources = inventory.with_name("Funded deal sources.md").read_text()
            if render_funded(read_evidence, capture.parent) != saved_sources:
                raise ValueError("The recovered funded-source report differs from its evidence")
    portfolio_note = snapshot / "vault/FHB Operations/Reports/Leo portfolio inventory.md"
    if portfolio_note.is_file():
        import re
        from portfolio_publish import input_packet
        saved = json.loads((snapshot / "exchange/input/portfolio.json").read_text())
        key = saved["portfolio"]["capture"]
        if not re.fullmatch(r"[0-9TZ-]+", key):
            raise ValueError("Invalid private portfolio capture reference")
        base = snapshot / "foundation/evidence/business-inventory" / (key + ".json")
        reconstructed = input_packet(base, saved["batch"], saved["prepared"])
        if reconstructed != saved:
            raise ValueError("The portfolio workflow input differs from the recovered profiles")
        flow = json.loads((ROOT / "n8n/portfolio.json").read_text())
        node = next(n for n in flow["nodes"] if n["type"].endswith(".code"))
        result = subprocess.run(["node", "-e", RENDER], text=True, capture_output=True, check=True,
                                input=json.dumps({"code": node["parameters"]["jsCode"], "packet": reconstructed}))
        if result.stdout != portfolio_note.read_text():
            raise ValueError("Recovered profiles did not reproduce the portfolio report")
    data = packet(leo, "recovery", checked, "Recovered saved capture")
    reports = {}
    for key, (_, _, title, _) in REPORTS.items():
        workflow = json.loads((ROOT / "n8n" / (key + ".json")).read_text())
        node = next(n for n in workflow["nodes"] if n["type"].endswith(".code"))
        result = subprocess.run(["node", "-e", RENDER], text=True, capture_output=True, check=True,
                                input=json.dumps({"code": node["parameters"]["jsCode"], "packet": data}))
        if not result.stdout.startswith("<!-- fhb-generated recovery -->\n# " + title + "\n"):
            raise ValueError("Recovered report has an unexpected heading: " + key)
        reports[key] = result.stdout
    if set(reports) != {"tasks", "deals", "finance", "marketing", "handoffs", "health"}:
        raise ValueError("Expected all six operations reports.")
    counts = render(reports["tasks"], reports["deals"])
    cloud=snapshot/"oracle-state/cloud-jobs"
    if cloud.is_dir():
        sys.path.insert(0,str(ROOT/"deployment/oracle"))
        from rehearse_backup import recover_evidence
        with tempfile.TemporaryDirectory() as tmp:
            restored=Path(tmp)/"restored"
            total=recover_evidence(snapshot,restored)
            counts+="\n## Oracle daily evidence\n\n"+f"Restored and rechecked {total:,} private evidence files."
            folder=restored/"daily-evidence"
            if (folder/"state.json").is_file():
                state=json.loads((folder/"state.json").read_text())
                complete=state.get("last_complete")
                if complete:
                    receipt=json.loads((folder/complete["receipt"]).read_text())
                    date=datetime.fromisoformat(receipt["verified_at"]).date().isoformat()
                    execution=int(receipt["execution"])
                    counts+=f" Last completed server scan: {date} (n8n run {execution})."
                    for lane in ("acquisitions","transactions"):
                        found=int(receipt["sources"][lane]["candidates"])
                        counts+=f" {lane.capitalize()} candidates: {found}."
            nightly=restored/"nightly-portfolio/last-complete.json"
            if nightly.is_file():
                nr=json.loads(nightly.read_text())
                counts+=(f" Nightly Slack portfolio for {nr['business_date']}: {int(nr['leads'])} Leo leads, "
                         f"{int(nr['matched'])} matched to underwriting threads, "
                         f"{int(nr['verified_saves'])} field saves verified, "
                         f"{int(nr['offer_observations'])} dated offer observations.")
            journals=list((restored/"field-writes").glob("*.json"))+list((restored/"reviewed-field-once").glob("*.receipt.json"))
            verified=sum(json.loads(j.read_text()).get("status")=="Verified" for j in journals)
            counts+=f" Verified native field edits in the recovered Oracle journal: {verified}."
    if (snapshot/"primary").is_dir():
        sys.path.insert(0,str(ROOT/"deployment/oracle"))
        from primary_backup import verify_primary
        primary = verify_primary(snapshot)
        counts += ("\n\nVerified cloud editing sources: " + str(len(primary["files"])) +
                   ". Nucleus checkpoint: " + primary["nucleus"]["tag"] +
                   ". Recording library: " + primary["nucleus"]["media_tag"] + ".")
    if summary:
        with summary.open("a") as output:
            output.write(counts + "\n")
    print("Recovered inputs rebuilt six reports and passed the original finance reconciliation checks.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    check(args.snapshot.resolve(), args.summary)
