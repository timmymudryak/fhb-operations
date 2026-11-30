"""Check the cross-references in a restored FHB private release. Run inside its temporary restore folder."""
import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
import zipfile

def rows(archive, name):
    with archive.open(name) as raw, io.TextIOWrapper(raw, encoding="utf-8", newline="") as text:
        return list(csv.DictReader(text))

def verify_audio(archive, name, wanted):
    with archive.open(name) as stream:
        sha = hashlib.sha256()
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(data)
    if sha.hexdigest() != wanted:
        raise ValueError("Recording bytes disagree with the file register.")

def main():
    with zipfile.ZipFile("indexes.zip") as catalog, zipfile.ZipFile("media.zip") as media:
        if catalog.testzip() or media.testzip():
            raise ValueError("A recovered archive failed its integrity check.")
        for name in ("Archived company file register.csv", "Encrypted volume checksums.json"):
            with catalog.open(name) as src, Path(name).open("xb") as dst:
                shutil.copyfileobj(src, dst)
        volumes = {}
        for row in rows(catalog, "Leo recordings by property.csv"):
            volumes.setdefault(row["Audio volume"], []).append(row)
        for name, records in volumes.items():
            with zipfile.ZipFile(io.BytesIO(media.read("Leo/" + name))) as inner:
                for row in records:
                    verify_audio(inner, row["Audio file"], row["SHA256"])
        legacy = [r for r in rows(catalog, "Carrot call recording register.csv") if r["Recovery status"] == "Audio saved"]
        for row in legacy:
            name = row["Original recording link"].rsplit("/", 1)[1]
            verify_audio(media, "Carrot and smrtPhone/" + name, row["Saved audio SHA256"])
            media.getinfo("Carrot and smrtPhone/" + Path(name).stem + ".txt")
        training = {r["drive_name"]: r["sha256"] for r in json.loads(catalog.read("Recording library source index.json"))}
        for name, sha in training.items():
            verify_audio(media, "Nucleus/" + name, sha)
    pieces = json.loads(Path("Encrypted volume checksums.json").read_text())
    with zipfile.ZipFile("encrypted-company-volumes.zip") as packed:
        expected = {"Encrypted records/" + p["name"] for p in pieces}
        if any(Path(p["name"]).name != p["name"] for p in pieces) or set(packed.namelist()) != expected:
            raise ValueError("Archive pieces differ from the private manifest.")
        for name in expected:
            destination = Path(name)
            destination.parent.mkdir(exist_ok=True)
            with packed.open(name) as src, destination.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    print("Verified recorded audio against its source hashes:", sum(map(len, volumes.values())), "Leo,", len(legacy), "historic phone,", len(training), "training.")

if __name__ == "__main__":
    main()
