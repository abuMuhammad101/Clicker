import { CheckCircle2, CircleAlert, Eye, EyeOff } from 'lucide-react'
import { useEffect, useId, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { FieldShell } from '@/fields/shared/FieldShell'
import { TextField } from '@/fields/text/TextField'
import { ApiError, apiGet, apiSend, setCsrfToken } from '@/lib/api'
import { Link } from '@/lib/Link'
import './auth.css'

function problemOf(caught: unknown, fallback = 'Could not reach the server. Check your connection and try again.') {
  if (caught instanceof ApiError) {
    const first = caught.validation ? Object.values(caught.validation)[0]?.[0] : undefined
    return first ?? caught.message
  }
  return fallback
}

/** A public POST: these screens are reached signed out, so take a CSRF token first, as sign-in does. */
async function post<T>(path: string, body: unknown): Promise<T> {
  const { csrf_token } = await apiGet<{ csrf_token: string }>('/auth/csrf/', { probe: true })
  setCsrfToken(csrf_token)
  return apiSend<T>('POST', path, body)
}

function Alert({ children }: { children: React.ReactNode }) {
  return (
    <p className="sign-in-form__error" role="alert">
      <CircleAlert className="sign-in-form__error-icon" aria-hidden="true" />
      {children}
    </p>
  )
}

/**
 * "Forgot password": an email in, the same answer out whether or not it has
 * an account (saying which would tell anyone who works here).
 */
export function ForgotForm() {
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async () => {
    if (!email.includes('@')) return setError('Enter the email you sign in with.')
    setBusy(true)
    setError(null)
    try {
      const body = await post<{ detail: string }>('/auth/password/forgot/', { email: email.trim() })
      setSent(body.detail)
    } catch (caught) {
      setError(problemOf(caught))
    } finally {
      setBusy(false)
    }
  }

  if (sent) {
    return (
      <div className="password-done">
        <p className="password-done__line">
          <CheckCircle2 className="size-5" aria-hidden /> Check your email
        </p>
        <p className="password-done__text">{sent}</p>
        <Link to="/login" className="login-card__link">
          Back to sign in
        </Link>
      </div>
    )
  }

  return (
    <form
      className="sign-in-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      {error && <Alert>{error}</Alert>}
      <p className="password-lead">We’ll email you a link to set a new password.</p>
      <div className="sign-in-form__fields">
        <TextField name="email" label="Email" placeholder="" value={email || null} onChange={(v) => setEmail(v ?? '')} />
      </div>
      <div className="sign-in-form__actions">
        <Link to="/login" className="login-card__link">
          Back to sign in
        </Link>
        <Button type="submit" disabled={busy} className="sign-in-form__submit h-[var(--control-height)]">
          {busy ? 'Sending…' : 'Send link'}
        </Button>
      </div>
    </form>
  )
}

type LinkState =
  | { status: 'checking' }
  | { status: 'bad'; message: string }
  | { status: 'ready'; name: string; username: string; firstTime: boolean }
  | { status: 'done'; username: string }

/**
 * Setting a password from an emailed link: the invitation's first password,
 * or a new one. The link is checked before anything is typed, so a dead link
 * says so at once.
 */
export function SetPasswordForm({ onTitle }: { onTitle: (title: string) => void }) {
  const params = new URLSearchParams(window.location.search)
  const uid = params.get('uid') ?? ''
  const token = params.get('token') ?? ''
  const [state, setState] = useState<LinkState>({ status: 'checking' })
  const [password, setPassword] = useState('')
  const [confirm, setConfirm] = useState('')
  const [reveal, setReveal] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const passwordId = useId()
  const confirmId = useId()

  useEffect(() => {
    post<{ name: string; username: string; first_time: boolean }>('/auth/password/check/', { uid, token })
      .then((body) => {
        setState({ status: 'ready', name: body.name, username: body.username, firstTime: body.first_time })
        onTitle(body.first_time ? `Welcome, ${body.name.split(' ')[0]}` : 'Set a new password')
      })
      .catch((caught) => setState({ status: 'bad', message: problemOf(caught) }))
  }, [uid, token, onTitle])

  const submit = async () => {
    if (password.length < 10) return setError('Use at least 10 characters.')
    if (password !== confirm) return setError('The two passwords don’t match.')
    setBusy(true)
    setError(null)
    try {
      const body = await post<{ username: string }>('/auth/password/set/', { uid, token, password })
      setState({ status: 'done', username: body.username })
      onTitle('Password set')
    } catch (caught) {
      setError(problemOf(caught))
    } finally {
      setBusy(false)
    }
  }

  if (state.status === 'checking') return <div className="login-card__loading" aria-busy="true" />
  if (state.status === 'bad') {
    return (
      <div className="password-done">
        <Alert>{state.message}</Alert>
        <Link to="/forgot-password" className="login-card__link">
          Get a new link
        </Link>
      </div>
    )
  }
  if (state.status === 'done') {
    return (
      <div className="password-done">
        <p className="password-done__line">
          <CheckCircle2 className="size-5" aria-hidden /> You can sign in now
        </p>
        <p className="password-done__text">
          Sign in as <strong>{state.username}</strong> with the password you just chose.
        </p>
        <Button asChild className="h-[var(--control-height)] self-start">
          <a href="/login">Sign in</a>
        </Button>
      </div>
    )
  }

  return (
    <form
      className="sign-in-form"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      {error && <Alert>{error}</Alert>}
      <p className="password-lead">
        {state.firstTime ? 'Choose a password to finish setting up your account. ' : ''}You’ll sign in as{' '}
        <strong>{state.username}</strong>.
      </p>
      <input type="text" name="username" autoComplete="username" value={state.username} readOnly hidden />
      <div className="sign-in-form__fields">
        <FieldShell label="New password" htmlFor={passwordId} helpText="At least 10 characters. A few words together work well.">
          <div className="sign-in-form__password">
            <Input
              id={passwordId}
              name="new-password"
              type={reveal ? 'text' : 'password'}
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <button
              type="button"
              className="sign-in-form__reveal"
              onClick={() => setReveal((value) => !value)}
              aria-label={reveal ? 'Hide password' : 'Show password'}
              aria-pressed={reveal}
            >
              {reveal ? <EyeOff className="size-4" aria-hidden /> : <Eye className="size-4" aria-hidden />}
            </button>
          </div>
        </FieldShell>
        <FieldShell label="Type it again" htmlFor={confirmId}>
          <Input
            id={confirmId}
            name="confirm-password"
            type={reveal ? 'text' : 'password'}
            autoComplete="new-password"
            value={confirm}
            onChange={(event) => setConfirm(event.target.value)}
          />
        </FieldShell>
      </div>
      <div className="sign-in-form__actions">
        <span />
        <Button type="submit" disabled={busy} className="sign-in-form__submit h-[var(--control-height)]">
          {busy ? 'Saving…' : 'Set password'}
        </Button>
      </div>
    </form>
  )
}
