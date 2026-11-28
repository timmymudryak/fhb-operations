"""Verify every exported field, original record identity and operational relationship."""
import argparse
import csv
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
import shutil
from zipfile import ZipFile

from knowledge import atomic
from migrate_assets import sha
from migrate_assets import MAPS

csv.field_size_limit(sys.maxsize)
SENSITIVE_SETTING = re.compile("secret|token|password|api.?key", re.I)

# Historical copy events and change history can legitimately reference retired documents.
LINKS = {
    "ScriptSection": {"document_id":"Document"},
    "Snippet": {"document_id":"Document"},
    "ChangeLog": {"document_id":"Document"},
    "CopyEvent": {"document_id":"Document"},
    "OnboardingProgress": {"document_id":"Document"},
    "RecordedCall": {"lead_id":"RecordedCallLead"},
    "RepOnboarding": {"rep_id":"User","manager_id":"User","primary_contact_id":"User"},
    "OnboardingAssignment": {"rep_onboarding_id":"RepOnboarding","rep_id":"User","manager_id":"User",
                             "resource_doc_id":"Document","reviewer_id":"User"},
    "QuizAttempt": {"rep_id":"User","manager_id":"User","assignment_id":"OnboardingAssignment"},
    "ScriptSelection": {"script_doc_id":"Document","selected_by_id":"User"},
    "DailyEntry": {"user_id":"User"},
    "CallReview": {"rep_id":"User","manager_id":"User","rep_onboarding_id":"RepOnboarding",
                   "recorded_call_id":"RecordedCall","recorded_call_lead_id":"RecordedCallLead"},
    "SelfReview": {"rep_id":"User","manager_id":"User","rep_onboarding_id":"RepOnboarding"},
    "RecurringTask": {"rep_id":"User","rep_onboarding_id":"RepOnboarding"},
}


def same(field, source, stored, field_type, ambiguous):
    if field == "is_sample":
        return type(stored) is bool and stored is (source.strip().lower() in ("true","yes","1"))
    if source == "":
        return stored is None
    if field_type in ("integer", "number"):
        if isinstance(stored, bool) or not isinstance(stored, (int, Decimal)):
            return False
        try:
            n=Decimal(source)
            return n.is_finite() and n == stored and (field_type!="integer" or n==n.to_integral_value())
        except InvalidOperation:
            return False
    if field_type == "boolean":
        v=source.casefold()
        return v in ("true","1","false","0") and type(stored) is bool and stored is (v in ("true","1"))
    if field_type in ("array","object"):
        try: expected=json.loads(source,parse_float=Decimal)
        except ValueError:
            ambiguous[field]+=1
            if field_type!="array":return False
            expected=[s.strip() for s in source.split(",") if s.strip()]
        return isinstance(stored,list if field_type=="array" else dict) and expected==stored
    return isinstance(stored,str) and source==stored


def compare_table(db, directory, name, schema, original, map_proofs):
    path=directory/(name+"_export.csv")
    before=sha(path)
    actual_ids={r[0] for r in db.execute("SELECT id FROM records WHERE entity=?", (name,))}
    seen=set()
    missing=[]
    affected=remaps=local_edits=0
    differences=Counter()
    ambiguous=Counter()
    examples=[]
    fields=suppressed=0
    with path.open(encoding="utf-8-sig",newline="") as input_file:
        reader=csv.DictReader(input_file)
        if reader.fieldnames and ("id" not in reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames)):
            raise ValueError("Missing or duplicate export headings in "+name)
        for source in reader:
            key=source.get("id")
            if not key or key in seen or None in source or any(val is None for val in source.values()):
                raise ValueError("Duplicate, unidentified or malformed export row in "+name)
            seen.add(key)
            row=db.execute("SELECT body FROM records WHERE entity=? AND id=?", (name,key)).fetchone()
            if row is None:
                missing.append(key);continue
            body=json.loads(row[0],parse_float=Decimal)
            different=[]
            for field,raw in source.items():
                fields+=1
                if name=="AppSetting" and field=="value" and SENSITIVE_SETTING.search(source.get("key","")):
                    suppressed+=1
                    # Isolate the retired source credential. A newly rotated local credential is valid.
                    if raw and raw==body.get(field):different.append(field)
                    continue
                setting=source.get("key")
                if name=="AppSetting" and field=="value" and setting in MAPS and setting in map_proofs:
                    proof=map_proofs[setting]
                    if body.get(field)==proof["route"]=="/geography/"+MAPS[setting]:
                        remaps+=1
                        continue
                if field not in body or not same(field,raw,body.get(field),schema.get(field,{}).get("type"),ambiguous):
                    different.append(field)
            if different:
                affected+=1
                if db.execute("SELECT 1 FROM changes WHERE entity=? AND record_id=? LIMIT 1",(name,key)).fetchone():
                    local_edits+=1
                differences.update(different)
                if len(examples)<25:examples.append({"id":key,"fields":different})
    if before!=sha(path):raise ValueError("The export changed during verification: "+name)
    surplus=sorted(actual_ids-seen)
    return {"export_rows":len(seen),"independent_rows":len(actual_ids),"comparable_fields":fields-suppressed,
            "credential_fields_separated":suppressed,"verified_map_routes":remaps,"rows_with_local_edit_history":local_edits,
            "missing_count":len(missing),"additional_count":len(surplus),
            "rows_with_field_differences":affected,"field_difference_counts":dict(differences),
            "ambiguous_source_encodings":dict(ambiguous),"examples":examples,"missing_examples":missing[:25],
            "additional_examples":surplus[:25],"registered_export_hash_matches":before==original,"source_hash":before}


def references(db):
    result=[]
    for entity, fields in LINKS.items():
        for field,parent in fields.items():
            # Table and field names in these expressions come only from LINKS.
            expression="json_extract(body,'$."+field+"')"
            cursor=db.execute("SELECT "+expression+",count(*) FROM records WHERE entity=? AND "+expression+
                              " IS NOT NULL AND "+expression+"!='' GROUP BY "+expression,(entity,))
            groups=dict(cursor)
            if not groups:continue
            parents={row[0] for row in db.execute("SELECT id FROM records WHERE entity=?",(parent,))}
            missing={key:n for key,n in groups.items() if key not in parents}
            result.append({"entity":entity,"field":field,"parent":parent,"references":sum(groups.values()),
                           "unmatched":sum(missing.values()),"different_unmatched_ids":len(missing),
                           "unmatched_id_examples":sorted(missing)[:25]})
    return result


@contextmanager
def source_files(location):
    if location.is_dir():
        yield location, {}
        return
    with ZipFile(location) as zipped, tempfile.TemporaryDirectory() as tmp:
        files=Path(tmp)
        manifest=json.loads(zipped.read("source-checksums.json"))
        if set(zipped.namelist())!=set(manifest)|{"source-checksums.json"}:
            raise ValueError("Unexpected files in original export inventory")
        for leaf,proof in manifest.items():
            if not re.fullmatch(r"[A-Za-z]+_export\.csv",leaf):raise ValueError("Invalid export name")
            path=files/leaf
            with zipped.open(leaf) as src, path.open("xb") as dest:shutil.copyfileobj(src,dest)
            if sha(path)!=proof["archived"]:raise ValueError("Archived source checksum differs")
        yield files,manifest


def compare(system, exports):
    with ZipFile(system/"original-project.zip") as archive:
        schemas={Path(name).stem:json.loads(archive.read(name))["properties"] for name in archive.namelist()
                 if name.startswith("base44/entities/") and name.endswith(".jsonc")}
    source_receipt=system/"source-archive/lineage.json"
    proofs=json.loads(source_receipt.read_text()).get("geography",{}) if source_receipt.is_file() else {}
    for setting,proof in proofs.items():
        if setting not in MAPS or sha(system/"maps"/MAPS[setting])!=proof["local_sha256"] or sha(system/"source-archive/original-geography"/MAPS[setting])!=proof["source_sha256"]:
            raise ValueError("Geography changed since the original map comparison")
    with sqlite3.connect((system/"nucleus.sqlite").as_uri()+"?mode=ro",uri=True) as db:
        db.execute("BEGIN")
        imports=dict(db.execute("SELECT entity,source_sha256 FROM imports"))
        if set(schemas)!=set(imports):raise ValueError("The recovered schema and the registered import inventory differ")
        with source_files(exports) as (source,register):
            rows={key:compare_table(db,source,key,schemas[key],imports[key],proofs) for key in sorted(schemas) if key!="User"}
            for key,tab in rows.items():
                if register:
                    record=register[key+"_export.csv"]
                    tab["registered_archive_matches"]=(record["original"]==imports[key] and record["archived"]==tab["source_hash"])
                    if not tab["registered_archive_matches"]:raise ValueError("Original inventory does not match the registered import")
        roster=json.loads((system/"roster.json").read_text())
        original_users={u["id"]:u for u in roster["joined"]}
        people={uid:json.loads(raw) for uid,raw in db.execute("SELECT id,body FROM records WHERE entity='User'")}
        roster_fields=sum(len(u) for u in original_users.values())
        changed_users=sum(any(people.get(key,{}).get(k)!=v for k,v in u.items()) for key,u in original_users.items())
        links=references(db)
    return {"checked":datetime.now(timezone.utc).isoformat(),"tables":rows,"reference_coverage":links,
            "summary":{"tables":len(rows),"source_rows":sum(t["export_rows"] for t in rows.values()),
            "fields":sum(t["comparable_fields"] for t in rows.values()),"different_rows":sum(t["rows_with_field_differences"] for t in rows.values()),
            "missing_rows":sum(t["missing_count"] for t in rows.values()),"additional_rows":sum(t["additional_count"] for t in rows.values()),
            "unchanged_source_exports":sum(t["registered_export_hash_matches"] for t in rows.values()),
            "verified_archive_exports":sum(t.get("registered_archive_matches",False) for t in rows.values()),
            "credential_fields_separated":sum(t["credential_fields_separated"] for t in rows.values()),
            "verified_map_routes":sum(t["verified_map_routes"] for t in rows.values()),
            "different_rows_with_local_history":sum(t["rows_with_local_edit_history"] for t in rows.values()),
            "ambiguous_fields":sum(sum(t["ambiguous_source_encodings"].values()) for t in rows.values()),
            "joined_accounts":len(original_users),"roster_fields":roster_fields,"different_accounts":changed_users,
            "extra_accounts":len(set(people)-set(original_users)),"source_invitations":len(roster["invitations"]),
            "relations":len(links),"references":sum(r["references"] for r in links),"unmatched_references":sum(r["unmatched"] for r in links)}}


if __name__=="__main__":
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("system",type=Path)
    parser.add_argument("exports",type=Path)
    parser.add_argument("--receipt",type=Path,required=True)
    args=parser.parse_args()
    result=compare(args.system.resolve(),args.exports.resolve())
    atomic(args.receipt,json.dumps(result,sort_keys=True,indent=2)+"\n")
    print(json.dumps(result["summary"],indent=2))
