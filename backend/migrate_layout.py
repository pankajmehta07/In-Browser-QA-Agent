"""Copy legacy local configuration/artifacts without deleting or replacing sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil

from backend.paths import ROOT


def fingerprint(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').digest()


def migrate_layout(root=None, *, apply=False):
    root = Path(root or ROOT).resolve()
    legacy = root / 'server'
    if legacy.is_symlink() or (legacy / 'data').is_symlink():
        raise ValueError('Symlinked legacy directories require manual migration.')
    entries = []
    if (legacy / '.env').exists():
        entries.append((legacy / '.env', root / '.env'))
    if (legacy / 'data').is_dir():
        for source in sorted((legacy / 'data').rglob('*')):
            if source.is_symlink():
                raise ValueError('Symlinked legacy data requires manual migration.')
            if source.is_file():
                entries.append((source, root / 'data' / source.relative_to(legacy / 'data')))
    pending = []
    for source, destination in entries:
        if source.is_symlink() or destination.is_symlink() or not destination.resolve().is_relative_to(root):
            raise ValueError('Unsafe migration path; no files copied.')
        expected = fingerprint(source)
        if destination.exists():
            if not destination.is_file() or fingerprint(destination) != expected:
                raise ValueError('Layout conflict: ' + str(destination.relative_to(root)) + '; no existing files overwritten.')
        else:
            pending.append((source, destination, expected))
    copied = 0
    if apply:
        for source, destination, expected in pending:
            destination.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(descriptor, 'wb') as output, source.open('rb') as incoming:
                    shutil.copyfileobj(incoming, output)
                if fingerprint(destination) != expected:
                    raise ValueError('Source changed during migration; original retained.')
            except BaseException:
                destination.unlink(missing_ok=True)
                raise
            copied += 1
    return {'copied': copied, 'pending': len(pending) - copied, 'unchanged': len(entries) - len(pending), 'originalsRetained': True}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Copy files after conflict checks; default is a dry run.')
    args = parser.parse_args()
    print(json.dumps(migrate_layout(apply=args.apply)))
