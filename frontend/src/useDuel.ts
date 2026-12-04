import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchAccount, useAccount } from './account'
import type { Calibration } from './calibration'
import {
  acceptChallenge,
  dropChallenge,
  getChallenges,
  sendChallenge,
  type Challenges,
  forfeitDuel,
  getDuel,
  startBotDuel,
  type BotLevel,
  joinQueue,
  leaveQueue,
  pollQueue,
  registerPlayer,
  submitRound,
  type DuelRound,
  type DuelView,
  type Foul,
} from './duelApi'
import { playerId } from './player'

// The duel client: lobby -> queue -> duel. Polls the server (1 s in the queue, 0.5 s in a duel) and
// keeps a clock offset from the lowest-latency reply, so both players' countdowns and the BARK! cue
// land at the same moment. A realtime socket can replace the polling without changing the page.

const QUEUE_POLL_MS = 1000
// Incoming friend challenges are checked this often while you're in the lobby.
const CHALLENGE_POLL_MS = 2000
const DUEL_POLL_MS = 500
const COUNTDOWN_S = 3

export type DuelStage =
  | { kind: 'lobby' }
  | { kind: 'joining' }
  | { kind: 'queue'; waitedS: number; window: number; inQueue: number }
  /** Waiting for a friend to accept your challenge. */
  | { kind: 'challenge'; id: string; friend: string; rated: boolean; expiresAt: number }
  | { kind: 'duel'; view: DuelView }

/** What the arena shows right now, worked out from the server's round times and the synced clock. */
export type Moment =
  | { kind: 'intro' }
  | { kind: 'countdown'; n: number }
  | { kind: 'wait' }
  | { kind: 'bark'; leftS: number }
  | { kind: 'scoring' }
  | { kind: 'result'; round: DuelRound; nextInS: number }
  | { kind: 'over' }

export function momentOf(view: DuelView, now: number): Moment {
  const r = view.round
  if (view.result || !r) return { kind: 'over' }
  const last = view.rounds.at(-1)
  if (now < r.starts_at) return last ? { kind: 'result', round: last, nextInS: r.starts_at - now } : { kind: 'intro' }
  if (now < r.starts_at + COUNTDOWN_S) return { kind: 'countdown', n: Math.ceil(r.starts_at + COUNTDOWN_S - now) }
  if (now < r.cue_at) return { kind: 'wait' }
  if (now < r.window_ends) return { kind: 'bark', leftS: r.window_ends - now }
  return { kind: 'scoring' }
}

function message(err: unknown): string {
  return err instanceof Error ? err.message : 'Something went wrong.'
}

export function useDuel() {
  // Signed in, you duel as your account (the server checks the session cookie); otherwise as this tab's guest.
  const { account, setAccount } = useAccount()
  const [guestId] = useState(playerId)
  const id = account?.id ?? guestId
  const [stage, setStage] = useState<DuelStage>({ kind: 'lobby' })
  const stageRef = useRef(stage)
  useEffect(() => {
    stageRef.current = stage
  }, [stage])
  const [error, setError] = useState<string | null>(null)
  const clock = useRef({ offset: 0, rttMs: Infinity })

  // Keep the offset from the fastest round trip: its midpoint is the best guess of when the server spoke.
  const synced = useCallback(async (request: () => Promise<DuelView>) => {
    const t0 = Date.now()
    const view = await request()
    const t1 = Date.now()
    if (t1 - t0 <= clock.current.rttMs) clock.current = { offset: view.server_now - (t0 + t1) / 2000, rttMs: t1 - t0 }
    return view
  }, [])

  const serverNow = useCallback(() => Date.now() / 1000 + clock.current.offset, [])

  const findMatch = useCallback(
    async (name: string, dog: string) => {
      setError(null)
      setStage({ kind: 'joining' })
      try {
        await registerPlayer({ id, name, dog })
        const status = await joinQueue(id)
        if (status.status === 'matched') setStage({ kind: 'duel', view: await synced(() => getDuel(status.duel_id, id)) })
        else if (status.status === 'waiting') {
          setStage({ kind: 'queue', waitedS: status.waited_s, window: status.window, inQueue: status.in_queue })
        } else setStage({ kind: 'lobby' })
      } catch (err) {
        setError(message(err))
        setStage({ kind: 'lobby' })
      }
    },
    [id, synced],
  )

  const cancel = useCallback(async () => {
    const was = stageRef.current
    setStage({ kind: 'lobby' })
    if (was.kind === 'challenge') await dropChallenge(id, was.id).catch(() => {})
    else await leaveQueue(id).catch(() => {})
  }, [id])

  // ---------- friend challenges ----------

  const [incoming, setIncoming] = useState<Challenges['incoming']>([])

  const challengeFriend = useCallback(
    async (name: string, dog: string, friend: { id: string; displayName: string }, rated: boolean) => {
      setError(null)
      setStage({ kind: 'joining' })
      try {
        await registerPlayer({ id, name, dog })
        await leaveQueue(id).catch(() => {})
        const out = (await sendChallenge(id, friend.id, rated)).outgoing
        if (!out) throw new Error('The challenge didn’t go through.')
        setStage({ kind: 'challenge', id: out.id, friend: friend.displayName, rated, expiresAt: out.expires_at })
      } catch (err) {
        setError(message(err))
        setStage({ kind: 'lobby' })
      }
    },
    [id],
  )

  const accept = useCallback(
    async (name: string, dog: string, challengeId: string) => {
      setError(null)
      setStage({ kind: 'joining' })
      try {
        await registerPlayer({ id, name, dog })
        const status = await acceptChallenge(id, challengeId)
        if (status.status !== 'matched') throw new Error('That challenge is no longer open.')
        setStage({ kind: 'duel', view: await synced(() => getDuel(status.duel_id, id)) })
      } catch (err) {
        setError(message(err))
        setStage({ kind: 'lobby' })
      }
    },
    [id, synced],
  )

  const decline = useCallback(
    async (challengeId: string) => setIncoming((await dropChallenge(id, challengeId).catch(() => null))?.incoming ?? []),
    [id],
  )

  // In the lobby, signed in: check for friends challenging you.
  const inLobby = stage.kind === 'lobby' && account != null
  useEffect(() => {
    if (!inLobby) return
    let stopped = false
    const tick = () =>
      void getChallenges(id)
        .then((c) => !stopped && setIncoming(c.incoming))
        .catch(() => {})
    tick()
    const timer = setInterval(tick, CHALLENGE_POLL_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [inLobby, id])

  // Waiting on a friend: poll until they accept (the duel starts) or the challenge lapses.
  const waitingOn = stage.kind === 'challenge' ? stage : null
  useEffect(() => {
    if (!waitingOn) return
    let stopped = false
    const timer = setInterval(async () => {
      try {
        const out = (await getChallenges(id)).outgoing
        if (stopped) return
        if (out?.duel_id) {
          const view = await synced(() => getDuel(out.duel_id!, id))
          if (!stopped) setStage({ kind: 'duel', view })
        } else if (!out) {
          setError(`${waitingOn.friend} didn’t accept.`)
          setStage({ kind: 'lobby' })
        }
      } catch (err) {
        if (!stopped) setError(message(err))
      }
    }, QUEUE_POLL_MS)
    // Leaving the page withdraws the challenge.
    const leave = () => void dropChallenge(id, waitingOn.id).catch(() => {})
    window.addEventListener('pagehide', leave)
    return () => {
      stopped = true
      clearInterval(timer)
      window.removeEventListener('pagehide', leave)
    }
  }, [waitingOn, id, synced])

  const playBot = useCallback(
    async (name: string, dog: string, level: BotLevel) => {
      setError(null)
      setStage({ kind: 'joining' })
      try {
        await registerPlayer({ id, name, dog })
        await leaveQueue(id).catch(() => {})
        const status = await startBotDuel(id, level)
        if (status.status !== 'matched') throw new Error('The bot didn’t show up.')
        setStage({ kind: 'duel', view: await synced(() => getDuel(status.duel_id, id)) })
      } catch (err) {
        setError(message(err))
        setStage({ kind: 'lobby' })
      }
    },
    [id, synced],
  )

  const backToLobby = useCallback(() => setStage({ kind: 'lobby' }), [])

  const submit = useCallback(
    async (duelId: string, round: number, blob: Blob, calibration: Calibration | null, position: 'ok' | Foul) => {
      try {
        const view = await synced(() => submitRound(duelId, id, round, blob, calibration, position))
        setStage({ kind: 'duel', view })
      } catch (err) {
        setError(message(err))
      }
    },
    [id, synced],
  )

  // Queue: poll until matched.
  const queued = stage.kind === 'queue'
  useEffect(() => {
    if (!queued) return
    let stopped = false
    const tick = async () => {
      try {
        const status = await pollQueue(id)
        if (stopped) return
        if (status.status === 'matched') {
          const view = await synced(() => getDuel(status.duel_id, id))
          if (!stopped) setStage({ kind: 'duel', view })
        } else if (status.status === 'waiting') {
          setStage({ kind: 'queue', waitedS: status.waited_s, window: status.window, inQueue: status.in_queue })
        } else setStage({ kind: 'lobby' })
      } catch (err) {
        if (stopped) return
        setError(message(err))
        setStage({ kind: 'lobby' })
      }
    }
    const timer = setInterval(() => void tick(), QUEUE_POLL_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [queued, id, synced])

  // Leaving the page while queued takes you out of the queue.
  useEffect(() => {
    if (!queued) return
    const leave = () => void leaveQueue(id).catch(() => {})
    window.addEventListener('pagehide', leave)
    return () => {
      window.removeEventListener('pagehide', leave)
    }
  }, [queued, id])
  useEffect(() => () => void (stageRef.current.kind === 'queue' && leaveQueue(id).catch(() => {})), [id])

  // Leaving mid-duel (Leave, another page, closing the tab) gives the duel up, so the opponent
  // isn't left waiting and the server doesn't hold you in it.
  const unfinished = stage.kind === 'duel' && stage.view.result == null
  useEffect(() => {
    if (!unfinished) return
    const leave = () => void forfeitDuel(id).catch(() => {})
    window.addEventListener('pagehide', leave)
    return () => {
      window.removeEventListener('pagehide', leave)
      if (stageRef.current.kind === 'duel' && stageRef.current.view.result == null) leave()
    }
  }, [unfinished, id])

  // Duel: poll for the opponent's progress and round results until it's over.
  const duelId = stage.kind === 'duel' ? stage.view.id : null
  const over = stage.kind === 'duel' && stage.view.result != null
  useEffect(() => {
    if (!duelId || over) return
    let stopped = false
    let inFlight = false
    const timer = setInterval(async () => {
      if (inFlight) return
      inFlight = true
      try {
        const view = await synced(() => getDuel(duelId, id))
        if (!stopped) setStage({ kind: 'duel', view })
      } catch (err) {
        if (!stopped) setError(message(err))
      } finally {
        inFlight = false
      }
    }, DUEL_POLL_MS)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [duelId, over, id, synced])

  // A ranked result moved your Elo and record: reload the account so Home and Profile show it.
  const rankedOver = over && stage.kind === 'duel' && stage.view.ranked
  const signedIn = account != null
  useEffect(() => {
    if (rankedOver && signedIn) void fetchAccount().then((next) => next && setAccount(next))
  }, [rankedOver, signedIn, setAccount])

  return {
    playerId: id,
    stage,
    error,
    serverNow,
    findMatch,
    playBot,
    cancel,
    submit,
    backToLobby,
    incoming,
    challengeFriend,
    accept,
    decline,
  }
}
