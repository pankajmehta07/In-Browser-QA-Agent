from fastapi import APIRouter, Request
router = APIRouter(tags=['identity'])


@router.get('/identity')
async def identity(request: Request):
    principal = getattr(request.state, 'identity', None)
    return {'mode': 'hosted' if principal else 'local_operator', **(principal or {})}
