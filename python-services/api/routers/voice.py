"""Explicit operator speech upload, with bounded memory and no persistent audio."""

import os
import asyncio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from core.ai_service import get_ai_service
from core.voice import MAX_AUDIO_BYTES, transcribe

router = APIRouter(prefix='/voice', tags=['voice previews'])


def enabled():
    return os.getenv('ENABLE_VOICE_INPUT', 'false').strip().lower() == 'true'


@router.get('/configuration')
async def configuration():
    return {'enabled': enabled(), 'maxBytes': MAX_AUDIO_BYTES, 'maxSeconds': 30, 'format': 'pcm16_mono_16000_wav'}


@router.post('/transcribe')
async def upload(request: Request):
    if not enabled():
        raise HTTPException(403, 'Voice input is disabled by the operator.')
    if request.headers.get('x-voice-consent') != 'true':
        raise HTTPException(422, 'Explicit audio transmission consent is required.')
    if request.headers.get('content-type', '').split(';')[0].strip().lower() != 'audio/wav':
        raise HTTPException(415, 'Upload PCM WAV audio only.')
    length = request.headers.get('content-length', '')
    if not length.isascii() or not length.isdigit() or len(length) > 7:
        raise HTTPException(411, 'A bounded Content-Length is required.')
    if not 44 <= int(length) <= MAX_AUDIO_BYTES:
        raise HTTPException(413, 'Audio must be under 1 MB.')
    content = bytearray()
    try:
        async with asyncio.timeout(15):
            async for chunk in request.stream():
                if len(content) + len(chunk) > int(length):
                    raise HTTPException(413, 'Audio exceeds the declared length.')
                content.extend(chunk)
    except TimeoutError:
        raise HTTPException(408, 'Audio upload timed out; no transcription was requested.') from None
    if len(content) != int(length):
        raise HTTPException(422, 'Audio upload was incomplete.')
    result = await transcribe(get_ai_service(), bytes(content))
    return JSONResponse(result, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
