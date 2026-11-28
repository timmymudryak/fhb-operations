"""Check the destinations and citations that connect the operations desk, playbooks and evidence."""
from functools import lru_cache
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from layout import ROOT


@lru_cache(maxsize=256)
def headings(path):
    found = set()
    for line in path.read_text().splitlines():
        match = re.match(r"^#{1,6} +(.+)$", line)
        if match:
            title = re.sub(r"[^\w\- ]", "", match[1].strip().lower())
            found.add(title.replace(" ", "-"))
    return found


def verify_links():
    documents = [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "sources").glob("*.md"),
                 *(ROOT / "vault").rglob("*.md")]
    issues = []
    checked = 0
    for page in documents:
        for line_no, line in enumerate(page.read_text().splitlines(), 1):
            for raw in re.findall(r"\]\(([^)\n]+)\)", line):
                link = urlsplit(raw)
                path = unquote(link.path)
                fragment = unquote(link.fragment)
                if link.netloc.casefold() == "github.com":
                    match = re.match(r"^/timmymudryak/fhb-operations/(blob|tree|commits)/main/(.+)$", path)
                    if not match:
                        continue
                    dest = ROOT / match[2]
                elif link.scheme or link.netloc:
                    continue
                else:
                    dest = (page.parent / path).resolve() if path else page
                checked += 1
                if not dest.exists() or not dest.resolve().is_relative_to(ROOT):
                    issues.append((page, line_no, raw))
                elif fragment and dest.is_file() and dest.suffix == ".md":
                    match = re.fullmatch(r"L(\d+)(?:-L(\d+))?", fragment)
                    if match:
                        start, end = int(match[1]), int(match[2] or match[1])
                        valid = 1 <= start <= end <= len(dest.read_text().splitlines())
                    else:
                        valid = fragment in headings(dest)
                    if not valid:
                        issues.append((page, line_no, raw))
    if issues:
        for page, no, link in issues:
            print(f"{page.relative_to(ROOT)}  line {no}  {link}")
        raise ValueError(f"{len(issues)} evidence or navigation links have missing targets.")
    print(f"Verified {checked} repository links across {len(documents)} desk, playbook and source pages.")


if __name__ == "__main__":
    verify_links()
