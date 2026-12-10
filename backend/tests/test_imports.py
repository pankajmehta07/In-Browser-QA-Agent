from io import BytesIO

import pytest
from openpyxl import Workbook

from backend.workbook_import import parse_workbook


def workbook_bytes(rows):
    book = Workbook()
    sheet = book.active
    sheet.title = "Module A"
    for row in rows:
        sheet.append(row)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_test_case_import_ignores_cover_rows_and_preserves_steps():
    data = workbook_bytes([["Cover", "Version 1"],
                           ["Test Case ID", "Scenario Description", "Steps to Execute", "Expected Result"],
                           ["QA-1", "Login", "Enter credentials", "Dashboard opens"]])
    imported = parse_workbook(data, "test-cases", "test.xlsx")
    assert imported["kind"] == "test-cases"
    assert imported["records"] == [{"id": "QA-1", "module": "Module A", "title": "Login",
                                     "precondition": "", "steps": "Enter credentials", "expected": "Dashboard opens",
                                     "actual": "", "status": "", "comments": ""}]


def test_import_rejects_unrecognized_or_empty_workbook():
    with pytest.raises(ValueError, match="non-empty"):
        parse_workbook(b"", "defects", "empty.xlsx")
    with pytest.raises(ValueError, match="No Findings"):
        parse_workbook(workbook_bytes([["Other", "Column"]]), "defects", "other.xlsx")
