import React, { useEffect, useRef, useState } from 'react';
import { AudioLines, Check, Square } from 'lucide-react';
import { apiRequest } from './api.js';

export default function VoiceInput({ onApply, disabled = false }) {
  const [enabled, setEnabled] = useState(false), [file, setFile] = useState(null);
  const [consent, setConsent] = useState(false), [text, setText] = useState('');
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const pending = useRef(null), active = useRef(true), fileInput = useRef(null);
  useEffect(() => {
    active.current = true;
    apiRequest('/voice/configuration').then(value => { if (active.current) setEnabled(value?.enabled === true); }).catch(() => {});
    return () => { active.current = false; pending.current?.abort(); };
  }, []);
  async function transcribe() {
    if (pending.current || !file || !consent || disabled) return;
    if (file.size < 44 || file.size > 1000000) { setError('Select a PCM WAV file under 1 MB.'); return; }
    const controller = new AbortController(); pending.current = controller;
    setBusy(true); setError(''); setText(''); setPreview(false);
    try {
      const result = await apiRequest('/voice/transcribe', { method: 'POST',
        headers: { 'Content-Type': 'audio/wav', 'X-Voice-Consent': 'true' }, body: file, signal: controller.signal });
      if (!active.current || controller.signal.aborted) return;
      if (typeof result?.text !== 'string' || !result.text.trim() || result.text.length > 2000 || result.reviewRequired !== true) throw new Error('Invalid transcript preview.');
      setText(result.text); setPreview(true);
    } catch (failure) {
      if (active.current) setError(controller.signal.aborted ? 'Preview stopped. The provider request may already have been charged; no instructions were applied.' : failure.message);
    } finally { pending.current = null; if (active.current) setBusy(false); }
  }
  if (!enabled) return null;
  return <details className="voice-input"><summary><AudioLines size={16} aria-hidden="true" />Voice input</summary>
    <div className="fast-fields">
      <label>Voice recording<input ref={fileInput} type="file" accept="audio/wav,.wav" disabled={busy || disabled} onChange={event => { setFile(event.target.files?.[0] || null); setText(''); setPreview(false); setError(''); setConsent(false); }} /></label>
      <p>PCM16 mono WAV, 16 kHz, up to 30 seconds and 1 MB. Audio is sent to the configured provider and is not stored by BrowserQA. Do not include credentials or private information.</p>
      <label className="fast-checkbox"><input type="checkbox" checked={consent} disabled={busy || disabled} onChange={event => setConsent(event.target.checked)} />Allow this audio to be sent for transcription</label>
      <div className="header-actions"><button type="button" className="secondary-button" disabled={busy || disabled || !consent || !file} onClick={transcribe}><AudioLines size={16} />Transcribe</button>
        {busy && <button type="button" className="secondary-button" onClick={() => pending.current?.abort()}><Square size={16} />Stop transcription</button>}</div>
      {error && <p role="alert">{error}</p>}
      {preview && <><label>Transcript preview<textarea aria-label="Transcript preview" maxLength={2000} value={text} onChange={event => setText(event.target.value)} /></label>
        <button type="button" disabled={busy || disabled || !text.trim()} onClick={() => { onApply(text.trim()); setText(''); setPreview(false); setFile(null); setConsent(false); if (fileInput.current) fileInput.current.value = ''; }}><Check size={16} />Use reviewed transcript</button></>}
    </div>
  </details>;
}
