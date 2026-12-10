"""Private, digest-bound artifacts and bounded deterministic image comparison."""
import hashlib
import io
import os
import stat
import uuid
import warnings
import zipfile
from pathlib import Path
from PIL import Image, ImageChops

LIMIT = 20 * 1024 * 1024
MAX_PIXELS = 8000000


class ArtifactError(ValueError):
    pass


def allocate(configured, suffix):
    root = Path(configured).resolve(strict=True)
    if not configured or not root.is_dir() or suffix not in {'.zip', '.png'}:
        raise ArtifactError('Configure private artifact storage.')
    path = root / (str(uuid.uuid4()) + suffix)
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    return path


def _bytes(reference, configured):
    try:
        root = Path(configured).resolve(strict=True)
        path = Path(reference).resolve(strict=True)
        if not configured or not root.is_dir() or not path.is_relative_to(root): raise ArtifactError()
        descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(descriptor, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 1 <= info.st_size <= LIMIT: raise ArtifactError()
            content = stream.read(LIMIT + 1)
        if len(content) > LIMIT: raise ArtifactError()
        return content
    except (OSError, TypeError, ValueError, RuntimeError):
        raise ArtifactError('Run artifact is unavailable.') from None


def publish(path, root, kind):
    content = _bytes(path, root)
    if kind == 'trace':
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries = archive.infolist()
                if not entries or len(entries) > 10000 or not any(item.filename.endswith('.trace') for item in entries): raise ArtifactError()
        except (zipfile.BadZipFile, OSError): raise ArtifactError('Invalid trace archive.') from None
    elif kind != 'final' or not content.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ArtifactError('Invalid artifact type.')
    os.chmod(path, 0o600)
    return {'path': str(path), 'sha256': hashlib.sha256(content).hexdigest(), 'bytes': len(content), 'kind': kind}


def read_artifact(reference, root):
    if not isinstance(reference, dict): raise ArtifactError('Run artifact is unavailable.')
    content = _bytes(reference.get('path'), root)
    if hashlib.sha256(content).hexdigest() != reference.get('sha256') or len(content) != reference.get('bytes'):
        raise ArtifactError('Run artifact changed after capture.')
    return content


def comparable(first, second):
    for key in ('test_id', 'test_revision', 'target_url'):
        if not first.get(key) or first[key] != second.get(key):
            raise ArtifactError('Compare only the same test revision and exact target.')


def compare_png(first, second):
    try:
        images = []
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            for content in (first, second):
                with Image.open(io.BytesIO(content)) as image:
                    if image.format != 'PNG' or image.width * image.height > MAX_PIXELS: raise ArtifactError()
                    images.append(image.convert('RGBA').convert('RGB'))
        if images[0].size != images[1].size: raise ArtifactError('Viewport dimensions differ; capture comparable runs.')
        difference = ImageChops.difference(*images)
        # Any changed RGB channel marks a pixel; no automatic pass/bug threshold.
        channels = difference.split()
        mask = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2]).point(lambda value: 255 if value else 0)
        changed = mask.histogram()[255]
        total = images[0].width * images[0].height
        return {'classification': 'visual_difference_not_confirmed_bug', 'changedPixels': changed,
                'totalPixels': total, 'changedRatio': changed / total, 'width': images[0].width, 'height': images[0].height}
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ArtifactError('Images are unsupported, oversized, or have different viewport dimensions.') from None
