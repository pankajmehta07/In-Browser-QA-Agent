"""Current runtime layout with read compatibility for pre-FastAPI installations."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


def load_environment(root=None):
    root = Path(root or ROOT)
    load_dotenv(root / '.env', override=False)
    load_dotenv(root / 'server' / '.env', override=False)


def data_root(root=None):
    root = Path(root or ROOT)
    configured = Path(os.getenv('QA_DATA_DIR') or 'data')
    return configured if configured.is_absolute() else root / configured


def data_roots(root=None):
    root = Path(root or ROOT)
    current, legacy = data_root(root), root / 'server' / 'data'
    return [current] if current.resolve() == legacy.resolve() else [current, legacy]


def artifact_paths(kind, name, root=None):
    if kind not in {'screenshots', 'traces', 'visual'} or not name or name in {'.', '..'} or '/' in name or '\\' in name:
        raise ValueError('Invalid artifact path.')
    result = []
    for base in data_roots(root):
        directory = (base / kind).resolve()
        target = (directory / name).resolve()
        if target.parent == directory:
            result.append(target)
    return result


def encryption_key_path(root=None):
    current, *legacy = [base / 'encryption.key' for base in data_roots(root)]
    if not os.getenv('ENCRYPTION_KEY') and current.is_file() and any(
            old.is_file() and old.read_bytes().strip() != current.read_bytes().strip() for old in legacy):
        raise ValueError('Encryption key conflict between current and legacy data directories; retain the original key.')
    return next((path for path in [current, *legacy] if path.is_file()), current)


load_environment()
