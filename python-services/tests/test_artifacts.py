import io
import tempfile
import unittest
import zipfile
from pathlib import Path


class ArtifactTests(unittest.TestCase):
    def test_reads_require_captured_digest_and_storage_containment(self):
        from core.run_artifacts import publish, read_artifact, ArtifactError
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            path = Path(directory, 'trace.zip')
            with zipfile.ZipFile(path, 'w') as archive: archive.writestr('trace.trace', '{}')
            artifact = publish(path, directory, 'trace')
            self.assertEqual(read_artifact(artifact, directory), path.read_bytes())
            path.write_bytes(b'changed')
            with self.assertRaises(ArtifactError): read_artifact(artifact, directory)
            alien = Path(outside, 'trace.zip'); alien.write_bytes(b'private')
            with self.assertRaises(ArtifactError): read_artifact({**artifact, 'path': str(alien)}, directory)

    def test_visual_comparison_is_bounded_and_not_a_bug_verdict(self):
        from PIL import Image
        from core.run_artifacts import compare_png, ArtifactError
        def png(color, size=(10, 10)):
            buffer = io.BytesIO(); Image.new('RGB', size, color).save(buffer, 'PNG'); return buffer.getvalue()
        report = compare_png(png('white'), png('black'))
        self.assertEqual(report['changedPixels'], 100)
        self.assertEqual(report['classification'], 'visual_difference_not_confirmed_bug')
        self.assertEqual(compare_png(png('white'), png('white'))['changedPixels'], 0)
        with self.assertRaises(ArtifactError): compare_png(png('white'), png('white', (11, 10)))

    def test_comparison_cannot_cross_target_or_definition_revision(self):
        from core.run_artifacts import comparable, ArtifactError
        source = {'test_id': 'one', 'test_revision': 3, 'target_url': 'https://staging.example/'}
        comparable(source, source)
        for extra in ({'test_id': 'other'}, {'test_revision': 4}, {'target_url': 'https://other.example/'}):
            with self.assertRaises(ArtifactError): comparable(source, {**source, **extra})
