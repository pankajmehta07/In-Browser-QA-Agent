from datetime import datetime, timezone
from io import BytesIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook


def _text(value):
    return "" if value is None else str(value).strip()


def parse_workbook(data, kind, file_name=""):
    if kind not in ("test-cases", "defects"):
        raise ValueError("Choose test-cases or defects.")
    if not isinstance(data, bytes) or not data:
        raise ValueError("Choose a non-empty .xlsx workbook.")
    if len(data) > 8 * 1024 * 1024:
        raise ValueError("Workbook exceeds the 8 MB limit.")
    try:
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                raise ValueError("Workbook expands beyond the safety limit.")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    except (BadZipFile, OSError, TypeError, ValueError) as error:
        if str(error) == "Workbook expands beyond the safety limit.":
            raise
        raise ValueError("The file could not be read as an .xlsx workbook.") from error
    records = []
    required = ("Test Case ID", "Scenario Description") if kind == "test-cases" else ("Severity", "Finding")
    try:
        for sheet in book.worksheets:
            iterator = sheet.iter_rows(values_only=True)
            headers = None
            for row in iterator:
                names = {_text(value).lower(): index for index, value in enumerate(row)}
                if all(name.lower() in names for name in required):
                    headers = names
                    break
            if not headers:
                continue

            def column(row, name):
                index = headers.get(name.lower())
                return _text(row[index]) if index is not None and index < len(row) else ""

            for row in iterator:
                if kind == "test-cases":
                    case_id, title = column(row, "Test Case ID"), column(row, "Scenario Description")
                    if not case_id or not title:
                        continue
                    records.append({"id": case_id, "module": sheet.title.strip(), "title": title,
                        "precondition": column(row, "Pre Condition"), "steps": column(row, "Steps to Execute"),
                        "expected": column(row, "Expected Result"), "actual": column(row, "Actual Result"),
                        "status": column(row, "Status"), "comments": column(row, "Misc (Comments)")})
                else:
                    title = column(row, "Finding")
                    if not title:
                        continue
                    records.append({"id": column(row, "ID") or str(len(records) + 1),
                        "severity": column(row, "Severity"), "title": title, "where": column(row, "Where"),
                        "observed": column(row, "What happens"), "expected": column(row, "Expected"),
                        "status": column(row, "Status")})
                if len(records) >= 5000:
                    break
            if len(records) >= 5000:
                break
    finally:
        book.close()
    if not records:
        raise ValueError("No sheets with a Test Case ID and Scenario Description column were found." if kind == "test-cases"
                         else "No Findings sheet with Severity and Finding columns was found.")
    return {"kind": kind, "fileName": _text(file_name)[:160],
            "importedAt": datetime.now(timezone.utc).isoformat(), "records": records}
