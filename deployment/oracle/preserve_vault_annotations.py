"""Preserve publisher-recovered Markdown in the encrypted vault, with original bytes and provenance."""
import hashlib
import os
from pathlib import Path
import re

from private_vault_notes import write_private

RECOVERED = Path('operations/recovered-report-edits')
DESTINATION = Path('FHB Operations/Inbox/Report annotations/Original recovered versions')


def preserve(source=Path('/srv/fhb/system/runtime-state') / RECOVERED,
             destination=Path('/srv/fhb/system/YIMMY FHB3M') / DESTINATION, origin='Oracle'):
    os.umask(0o077)
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = 0
    indexed = 0
    for original in sorted(source.glob('*.md')):
        if original.is_symlink() or not original.is_file():
            raise ValueError('Unexpected source type')
        match = re.fullmatch(r'(\d{8}T\d{6}Z)-[a-zA-Z0-9._-]+\.md', original.name)
        if not match:
            raise ValueError('Unrecognized recovered report filename')
        data = original.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        # Retain a receipt per original and source even if two inputs share bytes.
        snapshot = destination / (digest + '.md')
        receipt = destination / (origin + ' ' + original.stem + ' ' + digest + '.md')
        content = (f'# Recovered report version\n\nSource host: {origin}\n\n'
                   f'Publisher capture (UTC): {match[1]}\n\n'
                   f'Original file: {original.name}\n\nSHA-256: {digest}\n\n'
                   f'[Exact recovered report]({snapshot.name})\n').encode()
        for path, blob in ((snapshot, data), (receipt, content)):
            if not path.exists():
                # Link the complete file atomically so interruption cannot strand a partial original.
                write_private(path, blob)
                saved += 1
            if path.is_symlink() or path.read_bytes() != blob:
                raise ValueError('Existing recovered version differs')
        indexed += 1
    return {'originals_verified':indexed,'new_files':saved}


if __name__ == '__main__':
    print(preserve())
