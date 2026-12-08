"""Render the private PPC owner view to the authenticated SSH session only."""
import html
import json
from pathlib import Path
from uuid import UUID

ROOT=Path("/srv/fhb/system/runtime-state/cloud-jobs/ppc-grading")

def read(path,default):
    return json.loads(path.read_bytes()) if path.is_file() else default

def render(folder):
    health=read(folder/"health.json",{"state":"awaiting initial run"})
    state=read(folder/"state.json",{})
    issues=read(folder/"unresolved.json",{}); open_items=issues.get("open",{})
    esc=lambda text:html.escape(str(text or ""),quote=True)
    lines=["<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>",
           "<title>FHB PPC review</title><style>body{font:17px system-ui;max-width:54rem;margin:2rem auto;padding:0 1rem;color:#202529}li{margin:1rem 0}small{color:#585f65}</style>",
           "<h1>PPC leads needing review</h1>",f"<p>{esc(health['state'].replace('_',' ').title())} &nbsp; {esc(health.get('reason',''))}</p>"]
    if health.get("state")=="running":
        progress=read(folder/"progress.json",{})
        if progress.get("started")==health.get("started"):
            lines.append(f"<p>Checked {int(progress['processed'])} of {int(progress['inventory'])} opportunity records.</p>")
    if not state:
        lines.append("<p>Oracle has not completed its first live PPC review.</p>")
    else:
        lines.append(f"<p>Last review {esc(state['last_scan'])}. Phase {esc(state['phase'].replace('_',' '))}. {len(open_items)} unresolved.</p>")
        release=state.get("code_release") or {}
        lines.append(f"<p><small>Oracle release {esc(release.get('commit','unverified'))}. "
                     f"Sealed run {esc(state['receipt'])}.</small></p>")
        dry,pilot=state.get("dry_run") or {},state.get("pilot") or {}
        lines.append(f"<p>Read-only preflight candidates: {len(dry.get('eligible',{}))}. "
                     + (f"Pilot stage readback verified on GHL opportunity {esc(pilot['opportunity'])}." if pilot else "A live pilot is pending a genuinely eligible correction.")+"</p>")
        gates=state.get("semantic_gates",{})
        if gates:
            piloted=sum(bool(g.get("pilot")) for g in gates.values())
            lines.append(f"<p>Calibrated stage groups with a sealed preflight: {len(gates)}. Independent live pilot readbacks: {piloted}.</p>")
        from ppc_provider_health import material
        provider_issue=material(folder)
        if provider_issue:lines.append(f"<p>{esc(provider_issue['reason'])}.</p>")
        queue=state.get("advisory_queue",{})
        if queue:
            lines.append(f"<p>{len(queue)} private transcript evaluations are queued for the next available budget or provider window.</p>")
        summaries=state.get("advisory_counts",{})
        if summaries:
            lines.append("<p>Optional transcript review: "+", ".join(f"{esc(k)} ({int(v)})" for k,v in summaries.items())+".</p>")
        if state.get("advisory_proposals"):
            lines.append("<details><summary>Advisory transcript suggestions</summary><ol>")
            for oid,suggestion in state["advisory_proposals"].items():
                citations=", ".join(esc(c.get("kind"))+" "+esc(c.get("id")) for c in suggestion.get("citations",[]))
                lines.append(f"<li>{esc(suggestion.get('suggested_stage'))} &nbsp; {esc(oid)} <small>{citations}</small></li>")
            lines.append("</ol></details>")
        lines.append("<ol>")
        for oid,issue in sorted(open_items.items()):
            lead=issue.get("leo_id")
            try:
                lead=str(UUID(lead)) if lead else None
            except (ValueError,TypeError):
                lead=None
            link=f"<br><a href='https://leo.sm3marketing.com/leads/{lead}'>Open the matched Leo file</a>" if lead else ""
            evidence=", ".join(esc(k)+" "+esc(v) for k,v in issue.get("refs",[]) if k and v)
            lines.append(f"<li><b>{esc(issue['reason'])}</b> {esc(issue.get('stage',''))}{link}<br><small>GHL opportunity {esc(oid)}"
                         +(f"<br>Source records: {evidence}" if evidence else "")+"</small></li>")
        lines.append("</ol>")
        holds=issues.get("source_holds",{})
        if holds:
            lines.append(f"<details><summary>{len(holds)} source or automation holds</summary><p>Oracle rechecks these separately from decisions needing your attention.</p><ol>")
            for oid,item in sorted(holds.items()):
                lines.append(f"<li>{esc(item['reason'])}<br><small>GHL opportunity {esc(oid)}</small></li>")
            lines.append("</ol></details>")
    acceptance=read(folder/"ppc-prior.json",{}).get("archived_acceptance",{})
    if acceptance:
        total=len(acceptance); reproduced=sum(i["rule_reproduced"] for i in acceptance.values())
        lines.append(f"<details><summary>Archived grading checks</summary><p>{reproduced} of {total} original changes reproduced from primary evidence. The other {total-reproduced} verified original decisions remain preserved.</p><ol>")
        for case in acceptance.values():
            lines.append(f"<li>{esc(case['verified_stage'])} &nbsp; {esc(case['basis'])}<br><small>Leo {esc(case['leo_id'])}</small></li>")
        lines.append("</ol></details>")
    coverage=read(folder/"ppc-prior.json",{}).get("transcript_coverage",{})
    if coverage:
        lines.append(f"<p>Original evidence contained {int(coverage['source_calls_with_existing_transcript'])} existing call transcripts. "
                     f"{int(coverage['rep_seller_labels'])} identify rep and seller, {int(coverage['numbered_roles_corroborated'])} had corroborated numbered roles, "
                     f"and {int(coverage['rep_only'])} only contain rep lines. A speaker label alone cannot establish a decision or a delivered offer.</p>")
    delivery=read(folder/"slack-alerts.json",{})
    if delivery.get("unconfirmed"):
        lines.append(f"<p>Slack returned an indeterminate acknowledgement for {len(delivery['unconfirmed'])} previous alert(s). Their cases are held against duplicate delivery.</p>")
    if delivery.get("pending"):
        lines.append(f"<p>Private Slack delivery: {esc(delivery['pending'].get('status','pending'))}.</p>")
    lines.append("<p><a href='https://app.reidealsystems.com/v2/location/FXZL8dRea1kxuSiBF7L3/opportunities/list'>Open the GHL pipeline</a></p></html>")
    return "".join(lines)

if __name__=="__main__":
    print(render(ROOT))
