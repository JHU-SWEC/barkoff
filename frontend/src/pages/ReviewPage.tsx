import { useEffect, useRef, useState } from 'react'
import { Navigate } from 'react-router'
import { useAccount } from '../account'
import { LABELS, listReviewClips, saveReview, type Label, type ReviewClip } from '../clips'
import { PageHeader } from '../components/PageHeader'
import { TrainingCard } from '../components/TrainingCard'
import './ReviewPage.css'

type Kind = 'all' | 'solo' | 'duel'

// Admins only (server ADMIN_EMAILS): step through every player's stored clips, listen, and label
// each one for training (backend/training.py, export_clips.py), optionally with how dog-like it sounds.
// The server checks admin on every call.
export default function ReviewPage() {
  const { account, ready } = useAccount()
  const [clips, setClips] = useState<ReviewClip[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [unlabelledOnly, setUnlabelledOnly] = useState(true)
  const [kind, setKind] = useState<Kind>('all')
  const [index, setIndex] = useState(0)
  // The slider's value for one clip; another clip starts at its saved value, or at the automatic likeness.
  const [edit, setEdit] = useState<{ id: string; value: number } | null>(null)
  const [now] = useState(() => Date.now())
  const [busy, setBusy] = useState(false)
  const audioRef = useRef<HTMLAudioElement>(null)

  useEffect(() => {
    if (!account?.admin) return
    listReviewClips()
      .then(setClips)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load clips.'))
  }, [account?.admin])

  const queue = (clips ?? []).filter((c) => (kind === 'all' || c.kind === kind) && (!unlabelledOnly || c.label == null))
  const at = Math.min(index, Math.max(queue.length - 1, 0))
  const clip = queue[at] as ReviewClip | undefined
  const draft = clip && edit?.id === clip.id ? edit.value : (clip?.manualScore ?? Math.round((clip?.likeness ?? 0) * 20) / 20)
  const scored = clip != null && (edit?.id === clip.id || clip.manualScore != null)

  async function save(label: Label | null) {
    if (!clip || busy) return
    setBusy(true)
    setError(null)
    try {
      // The slider is only saved once you've moved it (or saved one before).
      const saved = await saveReview(clip.id, label, label && scored ? draft : null)
      setClips((all) => all!.map((c) => (c.id === clip.id ? { ...c, ...saved } : c)))
      // With "unlabelled only" the labelled clip drops out, so the same index is already the next one.
      if (!unlabelledOnly || label == null) setIndex(at + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save.')
    } finally {
      setBusy(false)
    }
  }

  // Keys 1-3 label and move on, R replays, arrows step through.
  const keys = useRef<{ save: typeof save; step: (by: number) => void } | null>(null)
  useEffect(() => {
    keys.current = { save, step: (by) => setIndex(Math.min(Math.max(at + by, 0), Math.max(queue.length - 1, 0))) }
  })
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || (e.target as HTMLElement).matches('input, select, textarea')) return
      const label = LABELS[Number(e.key) - 1]
      if (!keys.current) return
      if (label) void keys.current.save(label.value)
      else if (e.key === 'r' && audioRef.current) {
        audioRef.current.currentTime = 0
        void audioRef.current.play()
      } else if (e.key === 'ArrowRight') keys.current.step(1)
      else if (e.key === 'ArrowLeft') keys.current.step(-1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  if (!ready) return <p className="quiet">Loading…</p>
  if (!account) return <Navigate to="/login" replace />
  if (!account.admin) return <Navigate to="/" replace />

  const labelled = (clips ?? []).filter((c) => c.label != null).length

  return (
    <>
      <PageHeader kicker="Admin" title="Review">
        <p className="subline">
          Every player’s recordings, solo and duel, newest first. Label each one, then train the likeness model below
          (or export the set with <code>python backend/export_clips.py out/</code>).
        </p>
      </PageHeader>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {clips == null ? (
        !error && <p className="quiet">Loading clips…</p>
      ) : (
        <section className="card review-card" aria-live="polite">
          <div className="review-bar">
            <span className="quiet">
              {labelled} of {clips.length} labelled
            </span>
            <label className="review-toggle">
              Show
              <select
                value={kind}
                onChange={(e) => {
                  setKind(e.target.value as Kind)
                  setIndex(0)
                }}
              >
                <option value="all">All clips</option>
                <option value="solo">Solo</option>
                <option value="duel">Duel</option>
              </select>
            </label>
            <label className="review-toggle">
              <input
                type="checkbox"
                checked={unlabelledOnly}
                onChange={(e) => {
                  setUnlabelledOnly(e.target.checked)
                  setIndex(0)
                }}
              />
              Unlabelled only
            </label>
          </div>

          {!clip ? (
            <p className="quiet">{unlabelledOnly && clips.length ? 'Everything here is labelled.' : 'No clips stored yet.'}</p>
          ) : (
            <>
              <h2>
                Clip {at + 1} of {queue.length}
              </h2>
              <p className="quiet">
                {clip.kind === 'duel' ? 'Duel' : 'Solo'} · {clip.displayName} (@{clip.username}) ·{' '}
                {new Date(clip.createdAt).toLocaleString()}
                {Date.parse(clip.expiresAt) < now ? ' · expired' : ''}
              </p>
              <dl className="review-stats">
                <div>
                  <dt>Auto score</dt>
                  <dd className="num">{clip.score.toFixed(2)}</dd>
                </div>
                <div>
                  <dt>Loudness</dt>
                  <dd className="num">{clip.loudness.toFixed(2)}</dd>
                </div>
                <div>
                  <dt>Likeness</dt>
                  <dd className="num">{clip.likeness.toFixed(2)}</dd>
                </div>
                <div>
                  <dt>Label</dt>
                  <dd>{LABELS.find((l) => l.value === clip.label)?.name ?? '—'}</dd>
                </div>
              </dl>
              <audio ref={audioRef} key={clip.id} controls autoPlay preload="auto" src={clip.audioUrl}>
                Your browser can’t play this recording.
              </audio>
              <div className="review-labels" role="group" aria-label="Label">
                {LABELS.map((l, i) => (
                  <button
                    key={l.value}
                    className={`button ${clip.label === l.value ? 'button-primary' : 'button-secondary'}`}
                    type="button"
                    disabled={busy}
                    title={l.hint}
                    onClick={() => save(l.value)}
                  >
                    <kbd>{i + 1}</kbd> {l.name}
                  </button>
                ))}
              </div>
              <label className="review-slider">
                <span>
                  How dog-like it sounds (optional, overrides the label for training) <span className="num">{scored ? draft.toFixed(2) : '—'}</span>
                </span>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={draft}
                  onChange={(e) => setEdit({ id: clip.id, value: Number(e.target.value) })}
                />
              </label>
              <div className="card-actions">
                <button className="button button-secondary" type="button" disabled={at === 0} onClick={() => setIndex(at - 1)}>
                  Previous
                </button>
                <button
                  className="button button-secondary"
                  type="button"
                  disabled={at >= queue.length - 1}
                  onClick={() => setIndex(at + 1)}
                >
                  Skip
                </button>
                {(clip.label != null || clip.manualScore != null) && (
                  <button className="button button-secondary" type="button" disabled={busy} onClick={() => save(null)}>
                    Clear
                  </button>
                )}
              </div>
              <p className="quiet review-keys">
                Keys: <kbd>1</kbd> <kbd>2</kbd> <kbd>3</kbd> label and go to the next clip, <kbd>R</kbd> replays,{' '}
                <kbd>←</kbd> <kbd>→</kbd> step through.
              </p>
            </>
          )}
        </section>
      )}
      <TrainingCard />
    </>
  )
}
