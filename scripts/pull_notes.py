"""Bring approved main-branch notes into Obsidian and preserve concurrent edits."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

from layout import NOTE_DIRS, STATE, note_links
from verify import inspect_text


REQUIRED_NOTES = {"vault/FHB Home.md", "vault/FHB Operations/Operations desk.md"}


def is_note(name):
    if name in REQUIRED_NOTES:
        return True
    parts = Path(name).parts
    if parts[:2] != ("vault", "FHB Operations"):
        return False
    if len(parts) == 3:
        return name.endswith(".base")
    return len(parts) >= 4 and parts[2] in NOTE_DIRS and name.endswith((".md", ".base"))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest() if text is not None else None


def plan_change(name, physical, baseline, incoming, cfg):
    if name in REQUIRED_NOTES and incoming is None:
        raise ValueError("The operations desk needs this note. Review its deletion: " + name)
    if physical.resolve() != physical or cfg["vault"] not in physical.parents:
        raise ValueError("Linked or unexpected vault path: " + name)
    local = note_links(physical.read_text(), name, cfg) if physical.is_file() else None
    if local == incoming:
        return None
    if digest(local) != baseline:
        raise ValueError("Both the vault and GitHub changed " + name + ". Both versions were preserved.")
    return (name, physical, local, incoming)


def write_note(path, contents):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(contents)
    os.replace(tmp.name, path)


def fast_forward(git, cfg, base):
    target = git("rev-parse", "origin/main").stdout.strip()
    if git("merge-base", "--is-ancestor", "HEAD", target, check=False).returncode:
        raise ValueError("The Mac and GitHub have diverging commits. Both versions were preserved.")
    names = git("diff", "--name-only", "--no-renames", "-z", "HEAD", target, "--").stdout.split("\0")
    changes = []
    for name in filter(None, names):
        if not is_note(name):
            if name == "README.md" or (name.startswith(("docs/", "sources/")) and name.endswith((".md", ".json", ".csv", ".tsv"))):
                continue
            raise ValueError("GitHub changed a workflow, setting or program. Review it before applying it to this Mac: " + name)
        physical = cfg["vault"] / Path(name).relative_to("vault")
        entry = git("ls-tree", target, "--", name).stdout
        if entry and not entry.startswith("100644 blob "):
            raise ValueError("Unexpected Git file mode for " + name)
        incoming = git("show", target + ":" + name).stdout if entry else None
        if incoming is not None:
            inspect_text(name, incoming)
        change = plan_change(name, physical, base.get(name), incoming, cfg)
        if change is not None:
            changes.append(change)

    for name, path, expected, data in changes:
        actual = note_links(path.read_text(), name, cfg) if path.is_file() else None
        if actual != expected:
            raise ValueError("The note changed during synchronization: " + name)
        if data is None:
            backup = STATE / "recovered-vault-notes" / target / Path(name).relative_to("vault")
            backup.parent.mkdir(parents=True, exist_ok=True)
            if not backup.exists():
                shutil.copy2(path, backup)
            path.unlink()
        else:
            write_note(path, note_links(data, name, cfg, outward=False))
    git("merge", "--ff-only", target)
    print("Applied GitHub update; " + str(len(changes)) + " local notes changed.")
