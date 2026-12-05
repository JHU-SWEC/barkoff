import { useEffect, useState } from 'react'
import { activateModel, getTraining, startTraining, type TrainingOverview } from '../training'

const POLL_MS = 2000
const pct = (x: number) => `${Math.round(x * 100)}%`

// Admins: train the likeness model on the labels from the Review page, compare, and switch it on.
export function TrainingCard() {
  const [data, setData] = useState<TrainingOverview | null>(null)
  const [error, setError] = useState<string | null>(null)
  const running = data?.status.running ?? false

  const act = (call: () => Promise<TrainingOverview>) =>
    call()
      .then((next) => {
        setData(next)
        setError(null)
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Something went wrong.'))

  useEffect(() => {
    void act(getTraining)
  }, [])
  // While a run is going, check on it.
  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => void act(getTraining), POLL_MS)
    return () => clearInterval(timer)
  }, [running])

  const counts = data?.counts ?? {}
  const active = data?.models.find((m) => m.active)

  return (
    <section className="card review-card" aria-labelledby="training-heading">
      <h2 id="training-heading">Likeness model</h2>
      <p className="quiet">
        Trains a small model on top of YAMNet from your labels: player recordings count{' '}
        {data?.models[0]?.metrics.humanWeight ?? 5}× as much as the benchmark’s real dogs and household sounds. A new
        model starts switched off; turn it on when its held-out numbers beat the current ones.
      </p>
      <p>
        Labelled: <span className="num">{counts.bark ?? 0}</span> barks, <span className="num">{counts.not_bark ?? 0}</span>{' '}
        not barks (needs {data?.minPerClass ?? 5} of each), <span className="num">{counts.unusable ?? 0}</span> unusable.
        Scoring now uses {active ? `model #${active.id}` : 'the pretrained likeness only'}.
      </p>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {data?.status.error && !running && <p className="form-error">Last run failed: {data.status.error}</p>}
      <div className="card-actions">
        <button className="button button-primary" type="button" disabled={!data || running} onClick={() => void act(startTraining)}>
          {running ? (data?.status.step ?? 'Training…') : 'Train a new model'}
        </button>
        {active && (
          <button className="button button-secondary" type="button" onClick={() => void act(() => activateModel(null))}>
            Switch off
          </button>
        )}
      </div>
      {data && data.models.length > 0 && (
        <table className="review-models">
          <thead>
            <tr>
              <th>Model</th>
              <th>Clips</th>
              <th title="Held-out player clips where passing the likeness gate matches your label">Gate right, now → new</th>
              <th title="Mean distance from your label (lower is better)">Error, now → new</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.models.map((m) => {
              const h = m.metrics.heldOut
              return (
                <tr key={m.id}>
                  <td>
                    #{m.id} <span className="quiet">{new Date(m.createdAt).toLocaleDateString()}</span>
                  </td>
                  <td className="num">
                    {m.metrics.playerClips} + {m.metrics.benchmarkClips}
                  </td>
                  <td className="num">
                    {pct(h.currentAgreement)} → {pct(h.newAgreement)} <span className="quiet">({h.clips})</span>
                  </td>
                  <td className="num">
                    {h.currentError.toFixed(2)} → {h.newError.toFixed(2)}
                  </td>
                  <td>
                    {m.active ? (
                      <strong>In use</strong>
                    ) : m.usable ? (
                      <button className="button button-secondary" type="button" onClick={() => void act(() => activateModel(m.id))}>
                        Use
                      </button>
                    ) : (
                      <span className="quiet" title="Scoring settings changed since this was trained">Outdated</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </section>
  )
}
