import { takeFileName } from '../format'
import { LIKENESS_GATE, SCORE_FORMULA } from '../score'
import type { Take } from '../useBarkRecorder'

export function ScoringPanel({ take }: { take: Take | null }) {
  const file = take ? takeFileName(take) : 'bark.webm'
  return (
    <section className="card scoring-card" aria-labelledby="scoring-heading">
      <h2 id="scoring-heading">Scoring</h2>
      <p>
        <code>python score.py {file}</code> decodes the clip with FFmpeg and prints three numbers:
      </p>
      <dl className="rows scoring">
        <div className="row">
          <dt>Loudness</dt>
          <dd>Short-term LUFS, 400 ms</dd>
        </div>
        <div className="row">
          <dt>Likeness</dt>
          <dd>YAMNet dog probability + similarity to real barks</dd>
        </div>
        <div className="row">
          <dt>Score</dt>
          <dd className="num">{SCORE_FORMULA}, if likeness is at least {LIKENESS_GATE}; otherwise 0</dd>
        </div>
      </dl>
    </section>
  )
}
