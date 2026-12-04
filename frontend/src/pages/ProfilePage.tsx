import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { logoutAccount, saveProfile, useAccount } from '../account'
import {
  acceptFriend,
  addFriend,
  listFriends,
  listSuggestions,
  removeFriend,
  type FriendList,
  type Suggestion,
} from '../friends'
import { listClips, type Clip } from '../clips'
import { DogSprite } from '../components/DogSprite'
import { CalibrationSummary } from '../components/CalibrationSummary'
import { Figure } from '../components/Figure'
import { PageHeader } from '../components/PageHeader'
import { StubNote } from '../components/StubNote'
import { useDog } from '../dogs'
import { fetchMatches, type MatchSummary } from '../duelApi'
import { loadSoloRecord } from '../soloResults'
import './ProfilePage.css'

export default function ProfilePage() {
  const { account, setAccount } = useAccount()
  const { best } = loadSoloRecord()
  const localBest = best ? best.score.toFixed(2) : '—'
  const accountBest =
    account?.bestSoloScore != null ? account.bestSoloScore.toFixed(2) : localBest

  if (!account) return <GuestProfile bestScore={localBest} />

  return (
    <SignedInProfile
      account={account}
      bestScore={accountBest}
      onAccount={setAccount}
      onSignedOut={() => setAccount(null)}
    />
  )
}

function GuestProfile({ bestScore }: { bestScore: string }) {
  return (
    <>
      <PageHeader kicker="Your corner" title="Profile">
        <StubNote>Mic check and best solo bark in this browser are real. Sign in for Elo, saved recordings, and a leaderboard row.</StubNote>
      </PageHeader>
      <div className="profile-layout">
        <div className="profile-main">
          <section className="card" aria-label="Player">
            <PlayerId name="Guest" />
            <Link className="text-button" to="/login">
              Sign in to save your name
            </Link>
            <RecordFigures elo="—" record="—" winRate="—" bestScore={bestScore} />
          </section>
          <section className="card" aria-labelledby="history-heading">
            <h2 id="history-heading">Recent duels</h2>
            <p className="quiet">Sign in once ranked duels exist to see match history here.</p>
          </section>
        </div>
        <CalibrationSummary />
      </div>
    </>
  )
}

function SignedInProfile({
  account,
  bestScore,
  onAccount,
  onSignedOut,
}: {
  account: NonNullable<ReturnType<typeof useAccount>['account']>
  bestScore: string
  onAccount: (account: NonNullable<ReturnType<typeof useAccount>['account']>) => void
  onSignedOut: () => void
}) {
  const [name, setName] = useState(account.displayName)
  const [handle, setHandle] = useState(account.username)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [clips, setClips] = useState<Clip[] | null>(null)
  const [clipsError, setClipsError] = useState<string | null>(null)
  const played = account.wins + account.losses
  const bestClip = clips?.[0] ?? null
  const serverBest = bestClip ? bestClip.score.toFixed(2) : bestScore

  useEffect(() => {
    setName(account.displayName)
  }, [account.displayName])

  useEffect(() => {
    let cancelled = false
    listClips('solo', 5)
      .then((next) => {
        if (!cancelled) {
          setClips(next)
          setClipsError(null)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setClips([])
          setClipsError(err instanceof Error ? err.message : 'Could not load recordings.')
        }
      })
    return () => {
      cancelled = true
    }
  }, [account.id])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onAccount(await saveProfile({ displayName: name, username: handle }))
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save.')
    } finally {
      setBusy(false)
    }
  }

  async function signOut() {
    try {
      await logoutAccount()
    } catch {
      // Drop the local session even if the server is down.
    }
    onSignedOut()
  }

  return (
    <>
      <PageHeader kicker="Your corner" title="Profile">
        <p className="subline">Your name, scored recordings, Elo and ranked duels are saved to your account.</p>
      </PageHeader>
      <div className="profile-layout">
        <div className="profile-main">
          <section className="card" aria-label="Player">
            <PlayerId name={account.displayName} />
            <p className="quiet profile-email">
              @{account.username} · {account.email}
            </p>
            <RecordFigures
              elo={String(account.elo)}
              record={`${account.wins}–${account.losses}`}
              winRate={played ? `${Math.round((account.wins / played) * 100)}%` : '—'}
              bestScore={serverBest}
            />
            <form className="profile-edit" onSubmit={onSubmit}>
              <label className="field">
                <span>Display name</span>
                <input value={name} onChange={(event) => setName(event.target.value)} maxLength={24} required />
              </label>
              <label className="field">
                <span>Username</span>
                <input
                  value={handle}
                  onChange={(event) => setHandle(event.target.value.toLowerCase())}
                  pattern="@?[a-z0-9_]{3,20}"
                  title="3 to 20 letters, numbers or _"
                  maxLength={21}
                  required
                />
              </label>
              {error && (
                <p className="form-error" role="alert">
                  {error}
                </p>
              )}
              <div className="card-actions">
                <button className="button button-primary" type="submit" disabled={busy || (name.trim() === account.displayName && handle === account.username)}>
                  Save
                </button>
                <button className="button button-secondary" type="button" onClick={signOut}>
                  Sign out
                </button>
              </div>
            </form>
          </section>
          <section className="card" aria-labelledby="barks-heading">
            <h2 id="barks-heading">Saved barks</h2>
            {clipsError ? (
              <p className="quiet">{clipsError}</p>
            ) : clips == null ? (
              <p className="quiet">Loading recordings…</p>
            ) : clips.length === 0 ? (
              <p className="quiet">No saved recordings yet. Score a take while signed in on Single player.</p>
            ) : (
              <ul className="profile-clips">
                {clips.map((clip) => (
                  <li key={clip.id}>
                    <div className="profile-clip-meta">
                      <span className="num">{clip.score.toFixed(2)}</span>
                      <span className="quiet">
                        {new Date(clip.createdAt).toLocaleString()}
                        {bestClip?.id === clip.id ? ' · Best' : ''}
                      </span>
                    </div>
                    <audio controls preload="metadata" src={clip.audioUrl}>
                      Your browser can’t play this recording.
                    </audio>
                  </li>
                ))}
              </ul>
            )}
          </section>
          <Friends />
          <RecentDuels accountId={account.id} />
        </div>
        <CalibrationSummary />
      </div>
    </>
  )
}

function Friends() {
  const [list, setList] = useState<FriendList | null>(null)
  const [suggested, setSuggested] = useState<Suggestion[]>([])
  const [query, setQuery] = useState('')
  const [note, setNote] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    listFriends()
      .then(setList)
      .catch((err) => setNote(err instanceof Error ? err.message : 'Could not load friends.'))
    listSuggestions()
      .then(setSuggested)
      .catch(() => {})
  }, [])

  // Every action reports back in the note line; list-changing ones also refresh the list.
  async function run(action: () => Promise<FriendList | string>) {
    setBusy(true)
    setNote(null)
    try {
      const out = await action()
      if (typeof out === 'string') {
        setNote(out)
        setList(await listFriends())
      } else setList(out)
      // Anyone just added or removed moves in or out of the quick add list.
      setSuggested(await listSuggestions().catch(() => suggested))
    } catch (err) {
      setNote(err instanceof Error ? err.message : 'Something went wrong.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="card" aria-labelledby="friends-heading">
      <h2 id="friends-heading">Friends</h2>
      <form
        className="profile-edit"
        onSubmit={(event) => {
          event.preventDefault()
          void run(() => addFriend(query)).then(() => setQuery(''))
        }}
      >
        <label className="field">
          <span>Add by @username or email</span>
          <input value={query} onChange={(event) => setQuery(event.target.value)} maxLength={254} required />
        </label>
        <div className="card-actions">
          <button className="button button-primary" type="submit" disabled={busy || !query.trim()}>
            Send request
          </button>
        </div>
      </form>
      {note && (
        <p className="quiet" role="status">
          {note}
        </p>
      )}
      {list && list.incoming.length > 0 && (
        <>
          <h3>Requests</h3>
          <ul className="rows">
            {list.incoming.map((p) => (
              <li className="row" key={p.id}>
                <span>
                  {p.displayName} <span className="quiet">@{p.username}</span>
                </span>
                <span className="card-actions">
                  <button className="button button-primary" disabled={busy} onClick={() => void run(() => acceptFriend(p.id))}>
                    Accept
                  </button>
                  <button className="button button-secondary" disabled={busy} onClick={() => void run(() => removeFriend(p.id))}>
                    Decline
                  </button>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {suggested.length > 0 && (
        <>
          <h3>Quick add</h3>
          <ul className="rows">
            {suggested.map((p) => (
              <li className="row" key={p.id}>
                <span>
                  {p.displayName} <span className="quiet">@{p.username}</span>
                  {p.mutual > 0 && (
                    <span className="quiet">
                      {' '}
                      · {p.mutual} mutual {p.mutual === 1 ? 'friend' : 'friends'}
                    </span>
                  )}
                </span>
                <button className="button button-secondary" disabled={busy} onClick={() => void run(() => addFriend(`@${p.username}`))}>
                  Add
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {list == null ? (
        !note && <p className="quiet">Loading friends…</p>
      ) : list.friends.length === 0 ? (
        <p className="quiet">No friends yet. Add one, then challenge them from Duel.</p>
      ) : (
        <ul className="rows">
          {list.friends.map((p) => (
            <li className="row" key={p.id}>
              <span>
                {p.displayName} <span className="quiet">@{p.username}</span>
              </span>
              <span className="card-actions">
                <span className="num">{p.elo} Elo</span>
                <button className="button button-secondary" disabled={busy} onClick={() => void run(() => removeFriend(p.id))}>
                  Remove
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

const RESULT_LABEL = { win: 'Won', loss: 'Lost', draw: 'Drew' }

function RecentDuels({ accountId }: { accountId: string }) {
  const [matches, setMatches] = useState<MatchSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    fetchMatches(10)
      .then((next) => !cancelled && setMatches(next))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : 'Could not load duels.'))
    return () => {
      cancelled = true
    }
  }, [accountId])

  return (
    <section className="card" aria-labelledby="history-heading">
      <h2 id="history-heading">Recent duels</h2>
      {error ? (
        <p className="quiet">{error}</p>
      ) : matches == null ? (
        <p className="quiet">Loading duels…</p>
      ) : matches.length === 0 ? (
        <p className="quiet">No ranked duels yet. Find a match on Duel.</p>
      ) : (
        <ol className="rows">
          {matches.map((m) => (
            <li className="row" key={m.id}>
              <span>
                {RESULT_LABEL[m.result]} vs {m.opponent}
                <span className="quiet"> · {new Date(m.finishedAt).toLocaleDateString()}</span>
              </span>
              <span className="num">
                {m.eloChange > 0 ? '+' : ''}
                {m.eloChange} Elo
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function PlayerId({ name }: { name: string }) {
  const dog = useDog()
  return (
    <div className="profile-id">
      <div className="profile-avatar">
        <DogSprite dog={dog} scale={1.5} className="profile-dog" label={`${dog.name} the ${dog.breed}`} />
      </div>
      <div>
        <h2>{name}</h2>
        <p className="quiet">
          With {dog.name} the {dog.breed} ·{' '}
          <Link className="text-button" to="/#your-dog">
            Change dog
          </Link>
        </p>
      </div>
    </div>
  )
}

function RecordFigures({
  elo,
  record,
  winRate,
  bestScore,
}: {
  elo: string
  record: string
  winRate: string
  bestScore: string
}) {
  return (
    <dl className="figures figures-profile">
      <Figure lead label="Elo" value={elo} />
      <Figure label="Record" value={record} />
      <Figure label="Win rate" value={winRate} />
      <Figure label="Best solo bark" value={bestScore} />
    </dl>
  )
}
