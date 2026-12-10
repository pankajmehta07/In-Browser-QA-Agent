"""Explicit, expiring consent for repeated execution of reviewed native plans."""

import os
from pydantic import BaseModel, ConfigDict, Field, model_validator
from core.saved_suite import SuiteSelection


def enabled():
    return all(os.getenv(flag, 'false').strip().lower() == 'true' for flag in
        ('ENABLE_SCHEDULED_SUITES', 'ENABLE_BACKGROUND_JOBS', 'ENABLE_SAVED_PLAN_RUNS'))


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    tests: list[SuiteSelection] = Field(min_length=1, max_length=5)
    confirmRepeatedExecution: bool
    intervalMinutes: int = Field(default=60, ge=60, le=10080)
    lifetimeHours: int = Field(default=24, ge=1, le=168)
    startsAfterMinutes: int = Field(default=1, ge=1, le=1440)
    maxRuns: int = Field(default=3, ge=1, le=24)

    @model_validator(mode='after')
    def consent(self):
        if not self.confirmRepeatedExecution or len({row.test_id for row in self.tests}) != len(self.tests):
            raise ValueError('Review distinct revisions and explicitly authorize repeated execution.')
        if self.startsAfterMinutes >= self.lifetimeHours * 60:
            raise ValueError('The first occurrence must be before consent expires.')
        return self


def public_schedule(row):
    result = {key: str(row[key]) if key in {'id', 'last_job_id', 'next_at', 'expires_at', 'created_at'} and row[key] is not None else row[key]
            for key in ('id', 'enabled', 'reason', 'target', 'interval_minutes', 'run_count', 'max_runs',
                        'next_at', 'expires_at', 'created_at', 'last_job_id')}
    result['tests'] = [{'testId': unit['test_id'], 'revision': unit['revision'], 'name': unit['snapshot']['name']}
                       for unit in row.get('payload', {}).get('units', [])]
    return result
