import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { useAccount } from '../account'
import { dropChallenge, getChallenges, type Challenges } from '../duelApi'
import { playClickBark } from '../sfx'

// A friend's challenge, as a banner across the top of every page in the shell (Duel shows its own).
// Accept opens Duel, which accepts it once your camera check passes. Signed in only.

const POLL_MS = 3000

export function ChallengeBanner() {
  const { account } = useAccount()
  const navigate = useNavigate()
  const [incoming, setIncoming] = useState<Challenges['incoming']>([])
  const [hidden, setHidden] = useState<string[]>([])

  const me = account?.id
  useEffect(() => {
    if (!me) return
    let stopped = false
    const tick = () =>
      void getChallenges(me)
        .then((c) => !stopped && setIncoming(c.incoming))
        .catch(() => {})
    tick()
    const timer = setInterval(tick, POLL_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [me])

  const challenge = me ? incoming.find((c) => !hidden.includes(c.id)) : undefined
  // One bark when a new challenge shows up.
  const shownId = challenge?.id
  useEffect(() => {
    if (shownId) playClickBark()
  }, [shownId])
  if (!challenge || !me) return null

  const hide = () => setHidden((h) => [...h, challenge.id])
  return (
    <div className="challenge-banner on-ink" role="alert">
      <p>
        <strong>{challenge.from.name}</strong> challenges you to a {challenge.rated ? 'rated' : 'unrated'} duel
      </p>
      <div className="challenge-banner-actions">
        <button
          className="button button-primary"
          onClick={() => {
            hide()
            navigate('/duel', { state: { acceptChallenge: challenge.id } })
          }}
        >
          Accept
        </button>
        <button
          className="button button-secondary"
          onClick={() => {
            hide()
            void dropChallenge(me, challenge.id).catch(() => {})
          }}
        >
          Decline
        </button>
      </div>
    </div>
  )
}
