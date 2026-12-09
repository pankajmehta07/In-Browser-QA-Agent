"""Task-local cancellation/progress hook; synchronous execution is unchanged."""

import asyncio
from contextvars import ContextVar


execution_checkpoint = ContextVar("execution_checkpoint", default=None)
execution_job = ContextVar("execution_job", default=None)


class JobAbort(asyncio.CancelledError):
    pass


async def checkpoint(**progress):
    handler = execution_checkpoint.get()
    if handler is not None:
        await handler(progress)
