"""One-time import of pre-PostgreSQL JSON records, retaining source backups."""

import asyncio
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

from backend.storage import RecordStore
from backend.paths import data_root, data_roots


DATA = data_root()
FILES = ("tests.json", "runs.json", "approvals.json", "run-metrics.json", "qa-imports.json")
METRIC_KEYS = ("totalExecutions", "passedExecutions", "failedExecutions", "flakyExecutions", "healedExecutions")


def _executions(run):
    if run.get("type") == "suite" and isinstance(run.get("tests"), list):
        return [entry for test in run["tests"] for entry in _executions(test.get("result") or test)]
    if isinstance(run.get("runs"), list) and run["runs"]:
        return [entry for item in run["runs"] for entry in _executions(item)]
    return [run]


def aggregate_run_metrics(records):
    totals = dict.fromkeys(METRIC_KEYS, 0)
    for record in records:
        for run in _executions(record.get("result") or record):
            totals["totalExecutions"] += 1
            field = {"passed": "passedExecutions", "failed": "failedExecutions", "flaky": "flakyExecutions"}.get(run.get("status"))
            if field:
                totals[field] += 1
            if run.get("wasHealed") or any(step.get("wasHealed") for step in run.get("steps", [])):
                totals["healedExecutions"] += 1
    return totals


def _read_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


async def import_legacy(data_dir=None, store=None):
    data_dir = Path(data_dir) if data_dir is not None else next(
        (path for path in data_roots() if any((path / name).is_file() for name in FILES)), DATA)
    store = store or RecordStore()
    await store.initialize()
    try:
        tests = _read_json(data_dir / "tests.json", [])
        runs = _read_json(data_dir / "runs.json", [])
        approvals = _read_json(data_dir / "approvals.json", [])
        imports = _read_json(data_dir / "qa-imports.json", {})
        for name, rows in (("tests", tests), ("runs", runs), ("approvals", approvals)):
            if not isinstance(rows, list) or any(not isinstance(row, dict) or not row.get("id") for row in rows):
                raise ValueError(f"Invalid {name}.json; nothing was imported.")
        if not isinstance(imports, dict):
            raise ValueError("Invalid qa-imports.json; nothing was imported.")
        retained = aggregate_run_metrics(runs)
        metrics = _read_json(data_dir / "run-metrics.json", retained)
        if not isinstance(metrics, dict):
            raise ValueError("Invalid run-metrics.json; nothing was imported.")
        if await store.get_record("migration", "legacy"):
            return {"alreadyImported": True}
        backup = data_dir / f"legacy-backup-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}"
        backup.mkdir(parents=True, exist_ok=False)
        for name in FILES:
            source = data_dir / name
            if source.is_file():
                shutil.copy2(source, backup / name)
        pool = await store._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute("SELECT pg_advisory_xact_lock(845925)")
                exists = await connection.fetchval("SELECT 1 FROM records WHERE team_id=$1 AND kind='migration' AND id='legacy'", store.team_id)
                if exists:
                    return {"alreadyImported": True}
                for kind, rows in (("test", tests), ("run", runs), ("approval", approvals), ("qa_import", list(imports.values()))):
                    for source in rows:
                        row = dict(source)
                        row_id = row.get("id") or row.get("kind")
                        if not row_id:
                            raise ValueError(f"A {kind} record has no ID.")
                        present = await connection.fetchval("SELECT 1 FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", store.team_id, kind, row_id)
                        if present:
                            continue
                        if kind == "test":
                            row["revision"] = 1
                        if kind == "run":
                            row["metrics"] = aggregate_run_metrics([row])
                        await store._put(connection, kind, row_id, row)
                        if kind == "test":
                            await connection.execute("INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,1,$3::jsonb) ON CONFLICT DO NOTHING",
                                                     store.team_id, row_id, json.dumps(row))
                offset = {key: max(0, int(metrics.get(key, 0)) - retained[key]) for key in METRIC_KEYS}
                await store._put(connection, "legacy_metrics", "offset", offset)
                await store._put(connection, "migration", "legacy", {"completedAt": datetime.now(timezone.utc).isoformat(),
                    "counts": {"tests": len(tests), "runs": len(runs), "approvals": len(approvals)}})
        return {"alreadyImported": False, "backup": str(backup), "tests": len(tests), "runs": len(runs)}
    finally:
        await store.close()


if __name__ == "__main__":
    print(asyncio.run(import_legacy()))
