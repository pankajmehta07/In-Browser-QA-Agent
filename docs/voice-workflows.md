# Voice instruction previews

The FastAPI workspace supports an optional voice-file preview in Test Runner,
new Page Agent conversations, and draft feedback. The existing text-only
workflows and Express dashboard are unchanged.

Enable `ENABLE_VOICE_INPUT=true` only on a private operator deployment with a
strong `SESSION_ADMIN_TOKEN`, the existing AI accounting migrations, and
`GROQ_API_KEY`. `STT_MODEL` retains the existing default
`whisper-large-v3-turbo`. No new provider or model is introduced. The local
gateway keeps the bearer token server-side and accepts audio only on the exact
transcription POST endpoint; other writes remain JSON-only.

Select a recording and explicitly consent to provider transmission. The supported
input is PCM16 mono WAV at 16 kHz, 0.1-30 seconds, under 1 MB. Unsupported formats
are rejected, not forwarded to decoders. This version uses file upload, not live
microphone capture or compressed recording conversion. WAV metadata and the
original filename are not sent. BrowserQA does not persist audio or cache
transcripts. Provider-side retention is governed by the operator's provider
agreement; do not record credentials or private information.

The transcript is untrusted text. Review and edit the preview, then choose
Use reviewed transcript to replace the current instruction, goal, or feedback.
Transcription does not parse instructions, save a test, alter authorization,
queue discovery or execute a browser. Those operations retain separate consent.
Changing the selected file clears the prior preview and consent.

Audio uses the same atomic daily AI ledger as text. Since the transcription
endpoint does not supply comparable text token usage, each request reserves and
charges an explicitly estimated application allowance of
`ceil(audio_seconds) * 500 + 2000`. This is not actual provider token usage or a
currency estimate. It never enlarges the existing daily ceiling. Errors and
cancelled/uncertain calls retain that allowance; there are no automatic retries.
Voice preview is not an Explorer request or a new Page Agent session budget.

Stopping or closing the preview aborts the client request; an already dispatched
provider call may still finish and be charged. No transcript is automatically
applied after cancellation. Retry only explicitly after reviewing the status.
Uploads have a 15-second receive deadline; provider processing retains the
existing configured AI timeout. The local gateway caps this route at 45 seconds.

Verification uses mocked provider transport, real-browser consent/preview checks
and disposable PostgreSQL accounting. A live speech-recognition quality test,
microphone UX, and language-specific accuracy evaluation remain unmeasured.
