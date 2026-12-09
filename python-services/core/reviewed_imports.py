"""Bounded, deterministic definition import previews; never execution authority."""
import base64
import hashlib
import io
import json
import uuid
import zipfile
from defusedxml.ElementTree import fromstring
from openpyxl import load_workbook
from stores.import_preview import preview, _plan

MAX_UPLOAD = 2 * 1024 * 1024


def definition(data):
    name, instruction = data.get('name'), data.get('instruction')
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 200 or not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 10000:
        raise ValueError('Definition name/instructions exceed import limits.')
    return {'name': name, 'instruction': instruction, 'variant': data.get('variant', 'original'),
            'reruns': data.get('reruns', 1), 'plan': _plan(data.get('plan'))}


def decode_preview(encoded, format, team):
    try: raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError): raise ValueError('Upload is not valid base64.') from None
    if not 1 <= len(raw) <= MAX_UPLOAD: raise ValueError('Upload exceeds 2 MiB.')
    digest = hashlib.sha256(raw).hexdigest()
    candidates, counts = [], {}
    if format == 'legacy':
        source = json.loads(raw.decode('utf-8-sig'))
        report = preview(source, team=team)
        counts = report['counts']
        records = source['records']
        for item in report['items']:
            if item['outcome'] != 'candidate' or item.get('kind') != 'test': continue
            record = records[item['index']]
            data = record['data']
            history = [row['data'] for row in source.get('revisions', []) if row.get('team_id') == team and row.get('test_id') == record['id']]
            candidates.append({'id': record['id'], 'definition': definition(data), 'sourceRevision': data.get('revision', 1), 'history': history})
    elif format == 'xlsx':
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 2000 or sum(item.file_size for item in entries) > 10 * 1024 * 1024: raise ValueError('Workbook expansion exceeds limits.')
                for item in entries:
                    name = item.filename.lower()
                    if item.file_size > max(1024, item.compress_size * 100) or 'externallinks/' in name or 'vbaproject' in name: raise ValueError('Active/external workbook content is unsupported.')
                    if name.endswith(('.xml', '.rels')):
                        tree = fromstring(archive.read(item))
                        if any(node.tag.rsplit('}', 1)[-1] == 'f' or node.attrib.get('TargetMode') == 'External' for node in tree.iter()): raise ValueError('Formulas and external relationships are unsupported.')
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
            try:
                if book.sheetnames != ['Tests']: raise ValueError('Use one Tests worksheet with Name and Instructions columns.')
                rows = book['Tests'].iter_rows(values_only=True)
                if tuple(next(rows, ())) != ('Name', 'Instructions'): raise ValueError('Workbook columns must be Name and Instructions.')
                for index, row in enumerate(rows):
                    if index >= 1000: raise ValueError('Preview is limited to 1000 definitions.')
                    if not any(value is not None for value in row): continue
                    data = definition({'name': row[0], 'instruction': row[1]})
                    candidates.append({'id': str(uuid.uuid5(uuid.NAMESPACE_URL, digest + ':' + str(index))), 'definition': data, 'sourceRevision': None, 'history': []})
            finally: book.close()
        except (zipfile.BadZipFile, KeyError, OSError): raise ValueError('Workbook is invalid or unsupported.') from None
    else: raise ValueError('Unsupported import format.')
    if len(candidates) > 1000: raise ValueError('Preview is limited to 1000 definitions.')
    return {'digest': digest, 'format': format, 'counts': counts, 'candidates': candidates}
