"""Verify an FHB recovery set or restore one exact source path. Requires Python 3.8+ and age."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

def sha_reader(stream):
    digest = hashlib.sha256()
    size = 0
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        digest.update(block)
        size += len(block)
    return digest.hexdigest(), size

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, required=True, help='Directory containing registers and downloaded archive pieces')
    parser.add_argument('--identity', type=Path, required=True, help='Separate age recovery key')
    parser.add_argument('--age', default='age', help='Path to the age program')
    parser.add_argument('--source', help='Exact Source collection from the file register')
    parser.add_argument('--path', help='Exact Original relative path from the file register')
    parser.add_argument('--output', type=Path, help='New file for a single record restore')
    args = parser.parse_args()
    selected = [args.source, args.path, args.output]
    if any(selected) and not all(selected):
        parser.error('A single-file restore requires --source, --path and --output together.')
    if args.output and args.output.exists():
        parser.error('Choose a new output file.')
    with (args.archive / 'Archived company file register.csv').open(newline='') as src:
        rows = list(csv.DictReader(src))
    if args.source:
        rows = [r for r in rows if r['Source collection'] == args.source and r['Original relative path'] == args.path]
        if len(rows) != 1:
            parser.error('The source and path must identify one record.')
    expected = {}
    for row in rows:
        expected.setdefault(int(row['Encrypted volume']), {})[row['SHA256']] = int(row['Bytes'])
    pieces = json.loads((args.archive / 'Encrypted volume checksums.json').read_text())
    checked = 0
    for volume, objects in sorted(expected.items()):
        parts = sorted((p for p in pieces if p['volume'] == volume), key=lambda p: p['part'])
        if not parts or [p['part'] for p in parts] != list(range(1, len(parts)+1)):
            raise ValueError('Missing or duplicate pieces in volume '+str(volume))
        with tempfile.TemporaryDirectory() as scratch:
            packed = Path(scratch) / 'volume.age'
            with packed.open('xb') as target:
                for part in parts:
                    name = part['name']
                    if Path(name).name != name:
                        raise ValueError('Invalid archive piece name')
                    fp = args.archive / name
                    if not fp.is_file():
                        fp = args.archive / 'Encrypted records' / name
                    with fp.open('rb') as src:
                        if sha_reader(src) != (part['sha256'], part['size']):
                            raise ValueError('Checksum mismatch for '+name)
                        src.seek(0)
                        shutil.copyfileobj(src, target)
            clear = Path(scratch) / 'volume.zip'
            subprocess.run([args.age, '-d', '-i', str(args.identity), '-o', str(clear), str(packed)], check=True)
            with zipfile.ZipFile(clear) as archive:
                if not args.source and set(archive.namelist()) != set(objects):
                    raise ValueError('Archive and file register disagree')
                for digest, size in objects.items():
                    with archive.open(digest) as src:
                        if sha_reader(src) != (digest, size):
                            raise ValueError('Original content checksum mismatch')
                    if args.output:
                        with args.output.open('xb') as dest, archive.open(digest) as src:
                            shutil.copyfileobj(src, dest)
                    checked += 1
    print('Verified', len(expected), 'volumes and', checked, 'distinct original files.')
if __name__ == '__main__':
    main()
