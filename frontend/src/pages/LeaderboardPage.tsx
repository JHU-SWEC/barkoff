import { useEffect, useState } from 'react'
import { useAccount } from '../account'
import { DogSprite } from '../components/DogSprite'
import { PageHeader } from '../components/PageHeader'
import { dogFor, useDog } from '../dogs'
import { fetchLeaderboard, type LeaderboardPlayer } from '../leaderboard'
import './LeaderboardPage.css'

export default function LeaderboardPage() {
  const { account } = useAccount()
  const myDog = useDog()
  const [players, setPlayers] = useState<LeaderboardPlayer[] | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    fetchLeaderboard(50)
      .then((next) => {
        if (!cancelled) {
          setPlayers(next)
          setError(null)
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setPlayers([])
          setError(err instanceof Error ? err.message : 'Could not load leaderboard.')
        }
      })
    return () => {
      cancelled = true
    }
  }, [account?.id, account?.displayName, account?.bestSoloScore])

  // Dogs are picked per browser, so only your own row shows your pick.
  const rows = (players ?? []).map((p) => {
    const you = account?.id === p.userId
    return { ...p, you, dog: you ? myDog : dogFor(p.displayName) }
  })
  const podium = rows.slice(0, 3)

  return (
    <>
      <PageHeader kicker="Global" title="Leaderboard">
        <p className="subline">Every account, ranked by Elo from ranked duels. Best solo bark updates when you upload a scored take.</p>
      </PageHeader>

      {error ? (
        <p className="quiet">{error}</p>
      ) : players == null ? (
        <p className="quiet">Loading rankings…</p>
      ) : players.length === 0 ? (
        <p className="quiet">No players yet. Create an account to appear here.</p>
      ) : (
        <>
          <ol className="podium" aria-label="Top three">
            {podium.map((player, i) => (
              <li className={`podium-step podium-${i + 1}`} key={player.userId}>
                <span className="podium-rank num">{i + 1}</span>
                <DogSprite dog={player.dog} scale={i === 0 ? 3 : 2} barking={i === 0} className="podium-dog" />
                <span className="podium-name">{player.displayName}</span>
                <span className="podium-elo num">{player.elo} Elo</span>
              </li>
            ))}
          </ol>

          <section className="card" aria-labelledby="table-heading">
            <h2 id="table-heading">Rankings</h2>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Rank</th>
                  <th scope="col">Player</th>
                  <th scope="col">Elo</th>
                  <th scope="col">Record</th>
                  <th scope="col">Best bark</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((player, i) => (
                  <tr key={player.userId} className={player.you ? 'row-you' : undefined}>
                    <td className="rank num">{i + 1}</td>
                    <th scope="row">
                      <span className="player-cell">
                        <DogSprite dog={player.dog} scale={1} className="player-dog" label={player.dog.breed} />
                        {player.you ? `${player.displayName} (you)` : player.displayName}
                      </span>
                    </th>
                    <td className="num">{player.elo}</td>
                    <td className="num">
                      {player.wins}–{player.losses}
                    </td>
                    <td className="num">{player.bestBark != null ? player.bestBark.toFixed(2) : '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </>
  )
}
