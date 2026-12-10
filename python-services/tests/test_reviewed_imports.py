import base64
import io
import json
import unittest
import zipfile


class ReviewedImportTests(unittest.TestCase):
    def test_legacy_preview_reuses_validation_and_never_grants_artifact_or_session_authority(self):
        from core.reviewed_imports import decode_preview
        from test_import_preview import bundle, record, TEST_ID
        raw = json.dumps(bundle(record(), record(kind='secret', id='private-secret'))).encode()
        report = decode_preview(base64.b64encode(raw).decode(), 'legacy', 'local')
        self.assertEqual(report['candidates'][0]['id'], TEST_ID)
        self.assertEqual(len(report['candidates']), 1)
        self.assertEqual(report['candidates'][0]['history'], [])
        self.assertNotIn('private-secret', str(report))

    def test_text_workbook_has_stable_row_ids_and_refuses_formulas_and_external_relationships(self):
        from openpyxl import Workbook
        from core.reviewed_imports import decode_preview
        def workbook(value):
            book = Workbook(); book.active.title = 'Tests'; book.active.append(['Name', 'Instructions']); book.active.append(['Smoke', value])
            output = io.BytesIO(); book.save(output); return output.getvalue()
        content = base64.b64encode(workbook('Check Catalog is visible.')).decode()
        first = decode_preview(content, 'xlsx', 'local')
        self.assertEqual(first['candidates'], decode_preview(content, 'xlsx', 'local')['candidates'])
        self.assertIsNone(first['candidates'][0]['definition']['plan'])
        with self.assertRaises(ValueError): decode_preview(base64.b64encode(workbook('=1+1')).decode(), 'xlsx', 'local')
        raw = io.BytesIO(workbook('Check title'))
        with zipfile.ZipFile(raw, 'a') as archive: archive.writestr('xl/externalLinks/externalLink1.xml', '<x/>')
        with self.assertRaises(ValueError): decode_preview(base64.b64encode(raw.getvalue()).decode(), 'xlsx', 'local')
