import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { loginAccount, oauthLogin, oauthUrl, registerAccount, useAccount, type OAuthProvider } from '../account'
import { DogSprite } from '../components/DogSprite'
import { dogById } from '../dogs'
import './LoginPage.css'

export default function LoginPage() {
  const navigate = useNavigate()
  const { setAccount } = useAccount()
  const [creating, setCreating] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [username, setUsername] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  // Back from Google or Apple: Supabase puts the token (or an error) in the URL fragment.
  useEffect(() => {
    const params = new URLSearchParams(window.location.hash.slice(1))
    const token = params.get('access_token')
    const failed = params.get('error_description')
    if (!token && !failed) return
    // Drop the token from the address bar and history.
    window.history.replaceState(null, '', window.location.pathname)
    const done = token ? oauthLogin(token) : Promise.reject(new Error(failed ?? 'Sign-in was cancelled.'))
    done
      .then((account) => {
        setAccount(account)
        navigate('/')
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Could not sign in.'))
  }, [navigate, setAccount])

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const account = creating
        ? await registerAccount(email, password, displayName, username)
        : await loginAccount(email, password)
      setAccount(account)
      navigate('/')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not sign in.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="login">
      <title>{creating ? 'Create account' : 'Sign in'} · Bark Off</title>
      <div className="login-poster on-ink">
        {/* The pack, mid-bark. */}
        <div className="login-pack" aria-hidden="true">
          {['corgi', 'husky', 'pug', 'beagle'].map((id, i) => (
            <DogSprite key={id} dog={dogById(id)} scale={2} barking={i % 2 === 0} flip={i % 2 === 1} />
          ))}
        </div>
        <p className="login-wordmark">
          Bark
          <br />
          Off
        </p>
        <p className="login-tagline">Loudest, doggiest bark wins.</p>
      </div>

      <div className="login-panel">
        <form className="login-form" onSubmit={onSubmit}>
          <h1>{creating ? 'Create account' : 'Sign in'}</h1>
          <p className="subline">
            Use your email, or sign in with Google or Apple.
          </p>

          <div className="login-fields">
            {creating && (
              <label className="field">
                <span>Display name</span>
                <input
                  value={displayName}
                  onChange={(event) => setDisplayName(event.target.value)}
                  autoComplete="nickname"
                  maxLength={24}
                  required
                />
              </label>
            )}
            {creating && (
              <label className="field">
                <span>Username (friends add you by this)</span>
                <input
                  value={username}
                  onChange={(event) => setUsername(event.target.value.toLowerCase())}
                  autoComplete="username"
                  pattern="@?[a-z0-9_]{3,20}"
                  title="3 to 20 letters, numbers or _"
                  maxLength={21}
                  required
                />
              </label>
            )}
            <label className="field">
              <span>Email</span>
              <input
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoComplete="email"
                required
              />
            </label>
            <label className="field">
              <span>Password</span>
              <input
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={creating ? 'new-password' : 'current-password'}
                minLength={8}
                required
              />
            </label>
            <button className="button button-primary" type="submit" disabled={busy}>
              {creating ? 'Create account' : 'Sign in'}
            </button>
            {error && (
              <p className="form-error" role="alert">
                {error}
              </p>
            )}
            <p className="login-or">or</p>
            <OAuthButton provider="google" label="Continue with Google" />
            <OAuthButton provider="apple" label="Continue with Apple" />
          </div>

          <button
            className="text-button login-switch"
            type="button"
            onClick={() => {
              setCreating((value) => !value)
              setError(null)
            }}
          >
            {creating ? 'Already have an account? Sign in' : 'New here? Create an account'}
          </button>

          <Link className="button button-secondary login-guest" to="/">
            Continue as guest
          </Link>
        </form>
      </div>
    </main>
  )
}

function OAuthButton({ provider, label }: { provider: OAuthProvider; label: string }) {
  const href = oauthUrl(provider)
  if (!href) {
    return (
      <button className="button button-secondary" type="button" disabled title="Set VITE_SUPABASE_URL to enable">
        {label}
      </button>
    )
  }
  return (
    <a className="button button-secondary" href={href}>
      {label}
    </a>
  )
}
