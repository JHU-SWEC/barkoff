// Friends on the server (backend/friends.py). Signed in only.

export interface Friend {
  id: string
  username: string
  displayName: string
  elo: number
}

export interface FriendList {
  friends: Friend[]
  /** Requests waiting for you to accept. Your own pending requests aren't listed. */
  incoming: Friend[]
}

const UNREACHABLE = 'The server isn’t reachable. Start it with python backend/server.py.'

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok) throw new Error(payload?.error ?? UNREACHABLE)
  return payload as T
}

export const listFriends = () => call<FriendList>('GET', '/api/friends')

export interface Suggestion extends Friend {
  /** Friends you have in common. */
  mutual: number
}

/** Quick add: up to 10 players you aren't connected to, most mutual friends first. */
export const listSuggestions = () =>
  call<{ suggestions: Suggestion[] }>('GET', '/api/friends/suggestions').then((r) => r.suggestions)

/** By @username, username or email. Resolves to a message to show. */
export const addFriend = (query: string) => call<{ message: string }>('POST', '/api/friends', { query }).then((r) => r.message)

export const acceptFriend = (id: string) => call<FriendList>('POST', `/api/friends/${id}/accept`)

/** Decline a request or remove a friend. */
export const removeFriend = (id: string) => call<FriendList>('DELETE', `/api/friends/${id}`)
