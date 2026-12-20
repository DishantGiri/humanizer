'use client';

import { useEffect, useState } from 'react';
import { Fingerprint, Loader2, Upload, Trash2 } from 'lucide-react';
import { parseUploadedFile, writingProfile, type WritingProfile } from '@/lib/api';

interface Props {
  token: string;
  onReady: (ready: boolean) => void;
}

export default function WritingProfileEditor({ token, onReady }: Props) {
  const [profile, setProfile] = useState<WritingProfile | null>(null);
  const [editing, setEditing] = useState(false);
  const [samples, setSamples] = useState<string[]>(['']);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const words = samples.join(' ').trim().split(/\s+/).filter(Boolean).length;

  useEffect(() => {
    let active = true;
    writingProfile(token, 'GET').then(data => {
      if (!active) return;
      setProfile(data);
      setEditing(!data);
      onReady(Boolean(data));
    }).catch(err => {
      if (active) setError(err.message);
    }).finally(() => {
      if (active) setBusy(false);
    });
    return () => { active = false; };
  }, [token, onReady]);

  async function upload(files: File[]) {
    if (!files.length) return;
    const current = samples.filter(s => s.trim());
    if (current.length + files.length > 5) return setError('Choose up to five samples in total.');
    if (files.some(file => file.size > 15 * 1024 * 1024)) return setError('Each file must be 15 MB or smaller.');
    setBusy(true);
    setError('');
    try {
      const parsed = await Promise.all(files.map(file => parseUploadedFile(file, token)));
      setSamples([...current, ...parsed.map(item => item.text)]);
      if (parsed.some(item => item.text.length > 20000)) setError('Shorten each sample to 20,000 characters or fewer.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not read the file.');
    } finally {
      setBusy(false);
    }
  }

  async function save(remove = false) {
    setBusy(true);
    setError('');
    try {
      const saved = remove ? await writingProfile(token, 'DELETE')
        : await writingProfile(token, 'POST', samples.map(s => s.trim()).filter(Boolean));
      setProfile(saved);
      setEditing(!saved);
      setConfirmDelete(false);
      setSamples(['']);
      onReady(Boolean(saved));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not update your profile.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card voice-panel" aria-label="Writing profile" aria-busy={busy}>
      <div className="voice-row">
        <Fingerprint size={20} />
        <strong>{profile && !editing ? 'Your writing profile' : 'Build your writing profile'}</strong>
        {busy && <Loader2 size={16} className="spinner-animate" />}
        {profile && !editing && !confirmDelete && (
          <>
            <button className="voice-btn push" disabled={busy} onClick={() => { setEditing(true); onReady(false); }}>Replace samples</button>
            <button className="voice-btn" aria-label="Delete profile" disabled={busy} onClick={() => { setConfirmDelete(true); onReady(false); }}><Trash2 size={15} /></button>
          </>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {confirmDelete && (
        <div className="voice-row">
          Delete your saved writing profile?
          <button className="voice-btn" disabled={busy} onClick={() => save(true)}>Delete profile</button>
          <button className="voice-btn" disabled={busy} onClick={() => { setConfirmDelete(false); onReady(true); }}>Cancel</button>
        </div>
      )}
      {profile && !editing && !confirmDelete && (
        <>
          <div className="voice-facts">
            <span><strong>{profile.word_count}</strong>sample words</span>
            <span><strong>{profile.average_sentence_words}</strong>words per sentence</span>
            <span><strong>{profile.average_paragraph_words}</strong>words per paragraph</span>
            <span><strong>{profile.short_sentence_percent}%</strong>sentences ≤ 8 words</span>
          </div>
          <p>Active on this account · {profile.contractions_per_100_words} contractions per 100 words
            {profile.connectors.length > 0 && <> · Frequent connectors {profile.connectors.map(word => '“' + word + '”').join(', ')}</>}</p>
        </>
      )}
      {editing && (
        <>
          <p>Paste your own writing or upload up to five TXT, Markdown, DOCX or PDF files. Use at least 40 words total. Your account saves style measurements only. The editor receives those measurements with your draft.</p>
          {samples.map((sample, i) => (
            <div className="voice-row" key={i}>
              <textarea aria-label={`Writing sample ${i + 1}`} value={sample} rows={4} disabled={busy}
                placeholder="Paste a sample of your writing here…"
                onChange={e => { setError(''); setSamples(samples.map((s, j) => i === j ? e.target.value : s)); }} />
              {samples.length > 1 && <button className="voice-btn" aria-label={`Remove sample ${i+1}`} disabled={busy}
                onClick={() => setSamples(samples.filter((_, j) => i !== j))}><Trash2 size={15} /></button>}
              {sample.length > 20000 && <p role="alert">Remove {sample.length - 20000} characters from sample {i + 1}.</p>}
            </div>
          ))}
          <div className="voice-row">
            <label className="voice-btn"><Upload size={15} />Upload samples
              <input className="voice-file" type="file" multiple disabled={busy} accept=".txt,.md,.markdown,.pdf,.docx"
                onChange={e => { upload(Array.from(e.target.files ?? [])); e.target.value = ''; }}/>
            </label>
            <span>{words} words</span>
            {profile && <button className="voice-btn" disabled={busy} onClick={() => { setSamples(['']); setEditing(false); onReady(true); setError(''); }}>Cancel</button>}
            <button className="voice-btn primary push" disabled={busy || words < 40 || samples.some(s => s.length > 20000)} onClick={() => save()}>Save profile</button>
          </div>
        </>
      )}
    </section>
  );
}
