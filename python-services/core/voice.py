"""Bounded speech-to-text previews. Audio is never stored or browser authority."""

import asyncio
import io
import math
import time
import wave

import groq
import httpx

from core.ai_service import AiConfigurationError, AiError, AiResponseError, redact, _provider_error

MAX_AUDIO_BYTES = 1000000


def pcm_audio(content):
    try:
        if not 44 <= len(content) <= MAX_AUDIO_BYTES or content[:4] != b'RIFF' or int.from_bytes(content[4:8], 'little') != len(content) - 8:
            raise ValueError()
        with wave.open(io.BytesIO(content), 'rb') as reader:
            if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getcomptype()) != (1, 2, 16000, 'NONE'):
                raise ValueError()
            frames = reader.getnframes()
            if not 1600 <= frames <= 480000:
                raise ValueError()
            samples = reader.readframes(frames)
            if len(samples) != frames * 2:
                raise ValueError()
        # Forward samples only, dropping untrusted filenames and optional metadata.
        canonical = io.BytesIO()
        with wave.open(canonical, 'wb') as writer:
            writer.setnchannels(1); writer.setsampwidth(2); writer.setframerate(16000)
            writer.writeframes(samples)
        return canonical.getvalue(), frames / 16000
    except (ValueError, wave.Error, EOFError, OverflowError):
        raise AiError('Upload a complete 0.1-30 second mono 16 kHz PCM16 WAV under 1 MB.', code='voice_invalid_audio', status_code=422) from None


async def transcribe(service, content):
    content, seconds = pcm_audio(content)
    settings = service.settings
    if not settings.api_key:
        raise AiConfigurationError()
    model = settings.models['voice']
    # Audio endpoints do not report comparable text token usage. This conservative
    # application allowance is estimated, not a provider token or currency figure.
    reserved = math.ceil(seconds) * 500 + 2000
    identity = await service.store.reserve(settings.scope, 'voice', model, reserved, settings.daily_budget)
    started = time.monotonic()

    async def settle(status, code=None):
        await service.store.settle(identity, status=status, input_tokens=0, output_tokens=0,
            charged_tokens=reserved, estimated=True, error_code=code)
    try:
        # This SDK's audio resource supplies /openai/v1 itself.
        async with groq.AsyncGroq(api_key=settings.api_key, base_url=settings.base_url.removesuffix('/openai/v1'),
                timeout=settings.timeout, max_retries=0, http_client=httpx.AsyncClient(transport=service.transport)) as client:
            response = await client.audio.transcriptions.create(model=model,
                file=('voice.wav', content, 'audio/wav'), response_format='json', temperature=0)
        text = getattr(response, 'text', None)
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise AiResponseError()
        text = redact(text.strip(), settings.api_key)
    except asyncio.CancelledError:
        await asyncio.shield(settle('cancelled', 'voice_cancelled'))
        raise
    except Exception as exc:
        error = exc if isinstance(exc, AiError) else _provider_error(exc)
        await settle('failed', error.code)
        raise error from None
    await settle('succeeded')
    return {'text': text, 'reviewRequired': True, 'metadata': {'provider': 'groq', 'model': model,
        'task': 'voice', 'requestId': identity, 'budgetTokens': reserved, 'tokensEstimated': True,
        'audioSeconds': seconds, 'cacheHit': False, 'latencyMs': round((time.monotonic() - started) * 1000)}}
