"""Pinned exact-rule passive rechecks; absence of a signal is not a business pass."""

import copy
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from core.site_scan import ScanPolicy, ScanBlocked, ScanOptions, run_scan


RULES = {"http_error", "missing_title", "missing_language", "missing_accessible_name", "missing_image_alt", "horizontal_overflow"}


class RecheckReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    scan_id: UUID
    revision: int = Field(ge=1, strict=True)
    finding_id: str = Field(min_length=1, max_length=80, strict=True)


def prepare_recheck(row, reference, target):
    if not row or row["revision"] != reference.revision or row["report"].get("version") != 1:
        raise ScanBlocked("recheck_evidence_changed_or_unavailable")
    finding = next((item for item in row["report"].get("findings", []) if item["id"] == reference.finding_id), None)
    if not finding or finding.get("recheckable") is not True or finding.get("rule") not in RULES:
        raise ScanBlocked("exact_recheck_not_supported_for_this_observation")
    url = ScanPolicy.from_env(target).destination(finding["location"], target)
    return {"url": url, "rule": finding["rule"], "reference": reference.model_dump(mode="json")}


async def run_recheck(pinned, save_report, progress):
    def scoped(report):
        result = copy.deepcopy(report)
        result["findings"] = [item for item in result["findings"] if item["rule"] == pinned["rule"]]
        result["source"] = pinned["reference"]
        observed = any(item.get("location") == pinned["url"] and item.get("http_status") is not None for item in result["pages"])
        result["outcome"] = ("observed_again" if result["findings"] else
                             "not_observed_on_recheck" if observed and not result.get("diagnostics") else "inconclusive")
        return result
    async def save(report):
        await save_report(scoped(report))
    report = await run_scan(pinned["url"], ScanOptions(max_pages=1, max_seconds=30, max_requests=50, max_bytes=2097152), save, progress)
    result = scoped(report)
    await save_report(result)
    return result
