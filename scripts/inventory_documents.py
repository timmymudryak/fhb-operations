"""Read native Leo PDFs from a dated file census and record page evidence privately."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "outputs/FHB Operations Studio/engine"))
from leo_reader import reader
from paths import atomic

LEO_FILES_HOST = "leo-crm-dev-files.s3.us-east-1.amazonaws.com"
MAX_BYTES = 40 * 1024 * 1024
PAGE_MARKERS = {
    "purchase_agreement": re.compile(r"\b(?:purchase and sale agreement|residential (?:real estate )?purchase agreement|real estate (?:purchase agreement|purchase contract|sales contract))\b"),
    "settlement_statement": re.compile(r"\b(?:settlement statement|closing disclosure|hud[ -]?1 settlement)\b"),
    "envelope_id": re.compile(r"\b(?:docusign envelope id|authentisign id|esign genie document id|esignature envelope id)\b"),
    "completion_certificate": re.compile(r"\bcertificate of completion\b"),
    "completed_status": re.compile(r"\bstatus\s*:\s*completed\b")
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_pdf(item):
    url = urlsplit(item["url"])
    if url.scheme != "https" or url.netloc != LEO_FILES_HOST or not url.path.startswith("/"):
        raise ValueError("Unrecognized private Leo attachment origin")
    if not 0 < item["size_bytes"] <= MAX_BYTES:
        return None, "outside_size_limit"
    for attempt in range(3):
        try:
            with build_opener(NoRedirect()).open(item["url"], timeout=35) as response:
                data = response.read(item["size_bytes"] + 1)
            if len(data) != item["size_bytes"]:
                return None, "size_differs"
            if b"%PDF-" not in data[:1024]:
                return None, "not_pdf_bytes"
            return data, None
        except HTTPError as exc:
            status = exc.code
            exc.close()
            if status not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                return None, "http_" + str(status)
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 2:
                return None, "download_incomplete"
        time.sleep(2 ** attempt)


def inspect_pdf(data):
    import pypdfium2 as pdfium
    result = {"sha256": hashlib.sha256(data).hexdigest(), "pages": 0, "textPages": 0, "markers": {}, "upperPageMarkers": {}}
    try:
        with pdfium.PdfDocument(data) as pdf:
            result["pages"] = len(pdf)
            for index, page in enumerate(pdf):
                try:
                    page_text = page.get_textpage()
                    try:
                        text = " ".join(page_text.get_text_bounded().casefold().split())
                        upper = page_text.get_text_bounded(0, page.get_height() * 0.65, page.get_width(), page.get_height())
                        upper = " ".join(upper.casefold().split())
                    finally:
                        page_text.close()
                finally:
                    page.close()
                result["textPages"] += int(len(text) >= 40)
                for key, pattern in PAGE_MARKERS.items():
                    if pattern.search(text):
                        result["markers"].setdefault(key, []).append(index + 1)
                    if pattern.search(upper):
                        result["upperPageMarkers"].setdefault(key, []).append(index + 1)
    except pdfium.PdfiumError:
        result["error"] = "pdf_read_incomplete"
    return result


def inspect_census(manifest):
    read_start = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results = []
    with reader() as fetch, ThreadPoolExecutor(max_workers=3) as pool:
        for row in manifest["rows"]:
            expected = {f["id"]: f for f in row["files"] if f["mime"] == "application/pdf"}
            if not expected:
                continue
            current = fetch("leo_lead_files_list", {"id": row["id"]})
            if row["id"] != current["lead_id"]:
                raise ValueError("Deal identity changed in the native file read")
            files = [f for f in current["files"] if f["mime_type"] == "application/pdf"]
            if len(files) != len(expected) or {f["id"] for f in files} != set(expected):
                raise ValueError("PDF list changed since the inventory capture")
            for f in files:
                recorded = expected[f["id"]]
                if f["size_bytes"] != recorded["bytes"] or f["name"] != recorded["name"]:
                    raise ValueError("File metadata changed since the inventory capture")
            for item, (data, error) in zip(files, pool.map(fetch_pdf, files)):
                result = {"id": item["id"], "deal": row["id"]}
                result.update({"error": error} if error else inspect_pdf(data))
                results.append(result)
    return {"schema": 1, "started": read_start, "ended": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scope": "Text-searchable PDF pages retrieved from the native Leo Files section.", "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new, dated output file")
    result = inspect_census(json.loads(args.manifest.read_text()))
    atomic(args.output, json.dumps(result, indent=2) + "\n")
    print(f"Read {len(result['results'])} private PDF file records.")


if __name__ == "__main__":
    main()
