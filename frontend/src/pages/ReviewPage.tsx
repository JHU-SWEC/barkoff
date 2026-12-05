import { useEffect, useState } from 'react'
import { Navigate } from 'react-router'
import { useAccount } from '../account'
import { listReviewClips, saveReview, type ReviewClip } from '../clips'
import { PageHeader } from '../components/PageHeader'
import './ReviewPage.css'

// Admins only (server ADMIN_EMAILS): step through every player's stored solo clips,
// listen, and record what each one should have scored. The server checks admin on every call.
export default function ReviewPage() {
  const { account, ready } = useAccount()
  const [clips, setClips] = useState<ReviewClip[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [unreviewedOnly, setUnreviewedOnly] = useState(true)
  const [index, setIndex] = useState(0)
  // The slider's value for one clip; another clip starts at its saved score, or at the automatic one.
  const [edit, setEdit] = useState<{ id: string; value: number } | null>(null)
  const [now] = useState(() => Date.now())
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!account?.admin) return
    listReviewClips()
      .then(setClips)
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not load clips.'))
  }, [account?.admin])

  const queue = (clips ?? []).filter((c) => !unreviewedOnly || c.manualScore == null)
  const at = Math.min(index, Math.max(queue.length - 1, 0))
  const clip = queue[at] as ReviewClip | undefined
  const draft = clip && edit?.id === clip.id ? edit.value : (clip?.manualScore ?? Math.round((clip?.score ?? 0) * 20) / 20)

  if (!ready) return <p className="quiet">Loading…</p>
  if (!account) return <Navigate to="/login" replace />
  if (!account.admin) return <Navigate to="/" replace />

  async function save(score: number | null) {
    if (!clip) return
    setBusy(true)
    setError(null)
    try {
      const saved = await saveReview(clip.id, score)
      setClips((all) => all!.map((c) => (c.id === clip.id ? { ...c, ...saved } : c)))
      // In "unreviewed only" the saved clip drops out, so the same index is already the next one.
      if (!unreviewedOnly || score == null) setIndex(at + 1)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save.')
    } finally {
      setBusy(false)
    }
  }

  const reviewed = (clips ?? []).filter((c) => c.manualScore != null).length

  return (
    <>
      <PageHeader kicker="Admin" title="Review">
        <p className="subline">
          Every stored solo clip, newest first. Listen and set the score it should have got (0 to 1).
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
              {reviewed} of {clips.length} reviewed
            </span>
            <label className="review-toggle">
              <input
                type="checkbox"
                checked={unreviewedOnly}
                onChange={(e) => {
                  setUnreviewedOnly(e.target.checked)
                  setIndex(0)
                }}
              />
              Unreviewed only
            </label>
          </div>

          {!clip ? (
            <p className="quiet">{unreviewedOnly ? 'All clips reviewed.' : 'No solo clips stored yet.'}</p>
          ) : (
            <>
              <h2>
                Clip {at + 1} of {queue.length}
              </h2>
              <p className="quiet">
                {clip.displayName} (@{clip.username}) · {new Date(clip.createdAt).toLocaleString()}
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
                  <dt>Your score</dt>
                  <dd className="num">{clip.manualScore != null ? clip.manualScore.toFixed(2) : '—'}</dd>
                </div>
              </dl>
              <audio key={clip.id} controls autoPlay preload="auto" src={clip.audioUrl}>
                Your browser can’t play this recording.
              </audio>
              <label className="review-slider">
                <span>
                  Score <span className="num">{draft.toFixed(2)}</span>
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
                <button className="button button-primary" type="button" disabled={busy} onClick={() => save(draft)}>
                  Save and next
                </button>
                <button
                  className="button button-secondary"
                  type="button"
                  disabled={at >= queue.length - 1}
                  onClick={() => setIndex(at + 1)}
                >
                  Skip
                </button>
                {clip.manualScore != null && (
                  <button className="button button-secondary" type="button" disabled={busy} onClick={() => save(null)}>
                    Clear score
                  </button>
                )}
              </div>
            </>
          )}
        </section>
      )}
    </>
  )
}
