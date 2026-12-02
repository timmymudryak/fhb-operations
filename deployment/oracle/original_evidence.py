"""Build and compare a private original-document catalog. No CRM writer or external analysis service.

Build from the private evidence directory (also works after restoring the encrypted archive):
    python original_evidence.py build EVIDENCE_ROOT PRIVATE_OUTPUT
Transfer PRIVATE_OUTPUT/catalog.json and its SHA-256 sidecar together via the existing private
Oracle transfer. Both belong in $FHB_CLOUD_SYSTEM/runtime-state/cloud-jobs/original-evidence/,
owned by the worker, files 0600, directory 0700. Catalog entries are references, not write permits.
"""
from collections import Counter
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID

MIB = 1024 * 1024
MAX_BYTES = 64 * MIB
STORAGE_HOST = "leo-crm-dev-files.s3.us-east-1.amazonaws.com"
HASH = re.compile(r"[0-9a-f]{64}")
ETAG = re.compile(r'"[A-Za-z0-9._-]{1,100}"')
NAME = "catalog.json"
REVIEWED = "reviewed_original"
METADATA = "prior_metadata_only"
NEW = "unreviewed_original"
CHANGED = "content_changed_since_review"


def packed(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def file_hash(path):
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(MIB), b""):
            digest.update(block)
    return digest.hexdigest()


def guid(value):
    if str(UUID(value)) != value:
        raise ValueError("Expected a canonical Leo identifier")
    return value


def read_json(path):
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def build(root):
    base = root / "transactions" / "document-review"
    manifest = read_json(base / "all-files-disposition.json")
    receipts = read_json(base / "download-readback.json")
    pages = read_json(base / "deduplicated-doc-pages.json")
    complete = read_json(base / "review-completion.json")
    ledger = read_json(root / "verified-field-ledger.json")
    if (receipts["errors"] or complete["download_errors"] or len(manifest) != complete["native_files_censused"]
            or len(receipts["receipts"]) != complete["file_references_with_verified_original_content"]):
        raise ValueError("Original review counts or download status disagree")
    proof = {}
    for receipt in receipts["receipts"]:
        form = Path(receipt["original_path"])
        lid, fid = guid(receipt["lead_id"]), guid(receipt["file_id"])
        if form.stem != fid or form.suffix.lower() not in {".pdf", ".jpg", ".jpeg", ".gif", ".png"}:
            raise ValueError("Unexpected original filename")
        paths = [folder / form.name for folder in (base / "originals", base.parent / "primary")]
        local = next((path for path in paths if path.is_file() and not path.is_symlink()), None)
        if (not local or (lid, fid) in proof or local.stat().st_size != receipt["bytes"]
                or file_hash(local) != receipt["sha256"] or receipt["sha256"] not in pages):
            raise ValueError("Original bytes disagree with their receipt")
        proof[lid, fid] = receipt
    entries = {}
    fields = []
    matched = set()
    for row in manifest:
        lid, fid = guid(row["lead_id"]), guid(row["file_id"])
        key = (lid, fid)
        if fid in entries:
            raise ValueError("A native file ID occurs more than once")
        reviewed = key in proof
        if bool(row.get("original_bytes_verified")) != reviewed:
            raise ValueError("Original review disposition and checksum inventory disagree")
        entry = {k: row[k] for k in ("lead_id", "file_id", "address", "filename", "bytes", "created_at", "document_class",
                                      "review_depth", "document_disposition", "specific_evidence_disposition")}
        entry.update(reviewed=reviewed, field_readbacks=[])
        if reviewed:
            original = proof[key]
            if (row.get("sha256") != original["sha256"] or row["bytes"] != original["bytes"]
                    or row["created_at"] != original["native_upload_utc"]):
                raise ValueError("Original evidence and source manifest disagree")
            entry.update(sha256=original["sha256"], reviewed_at=original["read_at"],
                         pages=len(pages[original["sha256"]]), page_index_sha256=sha256(packed(pages[original["sha256"]])).hexdigest())
            matched.add(key)
        entries[fid] = entry
    if matched != set(proof):
        raise ValueError("Original receipt absent from the disposition manifest")
    for row in ledger:
        source = row["source"]
        ids = [ref if isinstance(ref, str) else ref.get("id") for ref in source.get("sources", [])]
        targets = {fid for fid in ids if fid in entries and entries[fid]["reviewed"] and entries[fid]["lead_id"] == row["lead_id"]}
        if not targets:
            continue
        if (source["lead_id"] != row["lead_id"] or source["field"] != row["field"] or not row["readback_at"]
                or row["native_after"] is None or "value" not in source):
            raise ValueError("Verified field readback lacks its source identity or saved value")
        field = {"lead_id": row["lead_id"], "field": row["field"], "before": row["native_before"],
                 "saved_value": row["native_after"], "readback_at": row["readback_at"],
                 "original_event_at": source.get("event_at"), "source": source, "matched_file_ids": sorted(targets)}
        offset = len(fields)
        fields.append(field)
        for fid in targets:
            entries[fid]["field_readbacks"].append(offset)
    distinct = {record["sha256"] for record in proof.values()}
    if (len(distinct) != complete["distinct_hashed_documents_and_media"] or len(pages) != len(distinct)
            or sum(len(seq) for seq in pages.values()) != complete["pages_and_standalone_images_routed"]):
        raise ValueError("Page inventory and original reviews disagree")
    return {"schema": 1, "reviewed_at": complete["verified_at"], "records": entries, "field_readbacks": fields,
            "counts": {"references": len(entries), "original_reviews": len(proof), "unique_sha256": len(distinct),
                       "reviewed_pages_or_images": sum(map(len, pages.values())), "metadata_only": len(entries) - len(proof),
                       "linked_verified_field_readbacks": len(fields), "input_verified_field_ledger": len(ledger)}}


def publish(folder, catalog):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or folder.stat().st_mode & 0o077 or folder.stat().st_uid != os.geteuid():
        raise ValueError("Catalog destination must be a private worker-owned directory")
    data = packed(catalog)
    for name, content in ((NAME, data), (NAME + ".sha256", (sha256(data).hexdigest() + "\n").encode())):
        fd, tmp = tempfile.mkstemp(dir=folder)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, folder / name)
        finally:
            Path(tmp).unlink(missing_ok=True)


def load(folder):
    if folder.is_symlink() or folder.stat().st_mode & 0o077 or folder.stat().st_uid != os.geteuid():
        raise ValueError("Original catalog directory is not private")
    for path in (folder / NAME, folder / (NAME + ".sha256")):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size > 32 * MIB:
            raise ValueError("Original catalog is not a private worker-owned file")
    data = (folder / NAME).read_bytes()
    digest = sha256(data).hexdigest()
    if digest != (folder / (NAME + ".sha256")).read_text().strip():
        raise ValueError("Original catalog checksum mismatch")
    catalog = json.loads(data)
    if catalog["schema"] != 1 or catalog["counts"]["references"] != len(catalog["records"]):
        raise ValueError("Original catalog schema or inventory mismatch")
    return {**catalog, "catalog_sha256": digest}


def host_catalog():
    system = os.environ.get("FHB_CLOUD_SYSTEM")
    if not system:
        return None
    folder = Path(system) / "runtime-state" / "cloud-jobs" / "original-evidence"
    return load(folder) if folder.exists() else None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def identify(lid, row):
    """Only the exact original URL returned by the native file reader on Leo's observed object store."""
    fid = guid(row["id"])
    parsed = urlsplit(row.get("url") or "")
    parts = parsed.path.strip("/").split("/")
    if (parsed.scheme != "https" or parsed.netloc != STORAGE_HOST or parsed.fragment or len(parts) != 5
            or parts[0] != "tenants" or parts[2:] != ["leads", guid(lid), fid] or not guid(parts[1])
            or not parse_qs(parsed.query).get("X-Amz-Signature")):
        raise ValueError("Original file URL is not bound to the native lead and file")
    return sha256((parsed.netloc + parsed.path).encode()).hexdigest()


def content(lid, row, prior, opener):
    """Hash bytes on this host. Send only the existing signed GET and an optional validated ETag."""
    object_id = identify(lid, row)
    size = row.get("size_bytes")
    if type(size) is not int or not 0 <= size <= MAX_BYTES:
        return {"status": "size_outside_hash_limit"}
    headers = {}
    if (prior.get("lead_id") == lid and prior.get("file_id") == row["id"] and prior.get("bytes") == size
            and prior.get("object_id") == object_id and HASH.fullmatch(prior.get("sha256") or "")
            and ETAG.fullmatch(prior.get("etag") or "")):
        headers["If-None-Match"] = prior["etag"]
    try:
        with opener.open(Request(row["url"], headers=headers, method="GET"), timeout=25) as response:
            if response.status != 200 or response.geturl() != row["url"]:
                raise RuntimeError("Original download did not return a direct success")
            if response.headers.get("Content-Length") is not None and int(response.headers["Content-Length"]) != size:
                raise RuntimeError("Native and downloaded original byte counts disagree")
            h, received = sha256(), 0
            for block in iter(lambda: response.read(MIB), b""):
                received += len(block)
                if received > size:
                    raise RuntimeError("Original exceeded its reported byte count")
                h.update(block)
            if received != size:
                raise RuntimeError("Original download was incomplete")
            etag = response.headers.get("ETag", "")
            return {"object_id": object_id, "etag": etag if ETAG.fullmatch(etag) else None,
                    "sha256": h.hexdigest(), "hash_check": "streamed"}
    except HTTPError as error:
        status, tag = error.code, error.headers.get("ETag")
        error.close()
        if status == 304 and headers and (not tag or tag == prior["etag"]):
            return {"object_id": object_id, "etag": prior["etag"], "sha256": prior["sha256"], "hash_check": "object_unchanged"}
        raise RuntimeError("Original storage GET could not be verified") from None
    except (URLError, OSError):
        raise RuntimeError("Original storage GET unavailable") from None


def reconcile(lid, rows, catalog, previous, opener=None):
    transport = opener or build_opener(NoRedirect())
    entries = {}
    counts = Counter()
    for row in rows:
        fid = row["id"]
        if fid in entries:
            raise ValueError("Repeated native file identity")
        earlier = previous.get(fid, {})
        baseline = catalog["records"].get(fid) if catalog else None
        if baseline and baseline["lead_id"] != lid:
            baseline = None
            state = "catalog_lead_mismatch"
        else:
            state = None
        record = {"lead_id": lid, "file_id": fid, "bytes": row.get("size_bytes"), "uploaded_at": row.get("created_at")}
        if not catalog:
            state = "catalog_not_enrolled"
        else:
            try:
                record.update(content(lid, row, earlier, transport))
            except ValueError:
                record["status"] = "original_identity_or_size_not_verified"
            if not state:
                if not record.get("sha256"):
                    state = "original_not_hash_verified"
                elif not baseline:
                    state = NEW
                elif not baseline["reviewed"]:
                    same_metadata = baseline["bytes"] == record["bytes"] and baseline["created_at"] == record["uploaded_at"]
                    unchanged = not earlier.get("sha256") or earlier["sha256"] == record["sha256"]
                    state = METADATA if same_metadata and unchanged else "prior_metadata_changed"
                elif baseline["sha256"] != record["sha256"]:
                    state = CHANGED
                else:
                    state = REVIEWED
        record["review_state"] = state
        if state == REVIEWED:
            record["catalog_field_readbacks"] = baseline["field_readbacks"]
        if not earlier and state == NEW:
            counts["first_seen_unreviewed_this_run"] += 1
        counts[state] += 1
        entries[fid] = record
    return entries, dict(counts)


def readback_status(catalog, records, profile):
    indices = {idx for rec in records.values() for idx in rec.get("catalog_field_readbacks", [])}
    results = []
    for index in sorted(indices):
        prior = catalog["field_readbacks"][index]
        if prior["lead_id"] != profile["lead_id"]:
            raise ValueError("Original field readback belongs to another lead")
        field = prior["field"]
        current = profile["lead"].get(field)
        old = prior["saved_value"]
        same = type(old) is type(current) and current == old
        if not same and field in {"list_price", "buyer_emd_amount", "contract_price", "buyer_price"}:
            try:
                same = not isinstance(current, bool) and Decimal(str(current)) == Decimal(str(old))
            except InvalidOperation:
                pass
        state = "same_as_prior_readback" if same else "native_value_differs"
        if field not in profile["lead"]:
            state = "field_unavailable"
        elif current is None or isinstance(current, str) and not current.strip():
            state = "currently_blank"
        results.append({"catalog_field_readback": index, "field": field, "state": state,
                        "original_readback_at": prior["readback_at"], "live_value": current})
    return results


if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "build":
        raise SystemExit("Expected: build EVIDENCE_ROOT PRIVATE_OUTPUT")
    out = Path(sys.argv[3])
    publish(out, build(Path(sys.argv[2])))
    verified = load(out)
    print(json.dumps({"counts": verified["counts"], "catalog_sha256": verified["catalog_sha256"]}, sort_keys=True))
