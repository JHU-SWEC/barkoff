import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

// The signed-in player. Elo and the win/loss record come from Postgres;
// solo barks and calibration still live in this browser.
export interface Account {
  id: string
  email: string
  /** Unique handle friends add you by. */
  username: string
  displayName: string
  elo: number
  wins: number
  losses: number
  bestSoloScore: number | null
  /** Listed in the server's ADMIN_EMAILS: can open the clip Review page. */
  admin: boolean
}

const UNREACHABLE = 'The server isn’t reachable. Start it with python backend/server.py.'

async function post(path: string, body?: unknown): Promise<Account | null> {
  let res: Response
  try {
    res = await fetch(path, {
      method: 'POST',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok) throw new Error(payload?.error ?? UNREACHABLE)
  return (payload?.account as Account | undefined) ?? null
}

export async function fetchAccount(): Promise<Account | null> {
  let res: Response
  try {
    res = await fetch('/api/me')
  } catch {
    return null
  }
  if (!res.ok) return null
  const payload = await res.json().catch(() => null)
  return (payload?.account as Account | undefined) ?? null
}

export function registerAccount(email: string, password: string, displayName: string, username: string) {
  return post('/api/register', { email, password, displayName, username })
}

export function loginAccount(email: string, password: string) {
  return post('/api/login', { email, password })
}

// Google and Apple sign-in run through Supabase Auth, which sends the browser back to /login with an
// access token in the URL fragment. The server trades that token for its own session cookie.
export type OAuthProvider = 'google' | 'apple'

const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL as string | undefined

/** Where the Google/Apple button sends you, or null when Supabase isn't configured. */
export function oauthUrl(provider: OAuthProvider): string | null {
  if (!SUPABASE_URL) return null
  const back = `${window.location.origin}/login`
  return `${SUPABASE_URL}/auth/v1/authorize?provider=${provider}&redirect_to=${encodeURIComponent(back)}`
}

export function oauthLogin(accessToken: string) {
  return post('/api/login/oauth', { accessToken })
}

export function logoutAccount() {
  return post('/api/logout')
}

/** Change your display name, username, or both. */
export async function saveProfile(changes: { displayName?: string; username?: string }): Promise<Account> {
  let res: Response
  try {
    res = await fetch('/api/me', {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(changes),
    })
  } catch {
    throw new Error(UNREACHABLE)
  }
  const payload = await res.json().catch(() => null)
  if (!res.ok || !payload?.account) throw new Error(payload?.error ?? UNREACHABLE)
  return payload.account as Account
}

interface AccountContextValue {
  account: Account | null
  ready: boolean
  setAccount: (account: Account | null) => void
}

const AccountContext = createContext<AccountContextValue | null>(null)

export function AccountProvider({ children }: { children: ReactNode }) {
  const [account, setAccount] = useState<Account | null>(null)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    fetchAccount().then((next) => {
      setAccount(next)
      setReady(true)
    })
  }, [])

  return <AccountContext.Provider value={{ account, ready, setAccount }}>{children}</AccountContext.Provider>
}

export function useAccount(): AccountContextValue {
  const value = useContext(AccountContext)
  if (!value) throw new Error('useAccount must be used inside AccountProvider')
  return value
}
