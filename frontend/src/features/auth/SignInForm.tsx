import { CircleAlert, Eye, EyeOff } from 'lucide-react'
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { FieldShell } from '@/fields/shared/FieldShell'
import { TextField } from '@/fields/text/TextField'
import { ApiError } from '@/lib/api'
import './auth.css'

interface SignInFormProps {
  /** Re-authenticating an expired session: the account is fixed. */
  fixedUsername?: string
  onSubmit: (username: string, password: string, code?: string) => Promise<void>
  /** Rendered beside the submit button, e.g. "Sign in as someone else". */
  secondaryAction?: ReactNode
  /** Put the secondary action under the submit button instead of beside it (the sign-in page). */
  secondaryBelow?: boolean
  /** The submit button's words. The sign-in page says "Continue"; the dialog keeps "Sign in". */
  submitLabel?: string
}

/**
 * Username + password, composed from the registry's own pieces: TextField
 * for the username, and FieldShell around a password-type Input for the
 * password. Password is not a registry type — no model stores one — so it
 * gets the field chrome without becoming a field component.
 */
export function SignInForm({ fixedUsername, onSubmit, secondaryAction, secondaryBelow = false, submitLabel = 'Sign in' }: SignInFormProps) {
  const [username, setUsername] = useState(fixedUsername ?? '')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [reveal, setReveal] = useState(false)
  // Asked for only once the server says this account has a second step.
  const [code, setCode] = useState<string | null>(null)
  const passwordId = useId()
  const formRef = useRef<HTMLFormElement>(null)

  // Focus the first thing to type into: the username, or straight to the
  // password when the account is already known.
  useEffect(() => {
    const target = fixedUsername
      ? formRef.current?.querySelector<HTMLInputElement>('input[name="password"]')
      : formRef.current?.querySelector<HTMLInputElement>('input')
    target?.focus()
  }, [fixedUsername])

  const submit = async () => {
    if (!username.trim() || !password) {
      setError('Enter your email or username, and your password.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await onSubmit(username.trim(), password, code?.trim() || undefined)
    } catch (caught) {
      if (caught instanceof ApiError && caught.status === 428) {
        setCode('')
        return
      }
      // A wrong code leaves the password in place, so only the code is retyped.
      if (code === null) setPassword('')
      else setCode('')
      setError(
        // 400: wrong credentials. 429: too many failed attempts, locked for a while.
        caught instanceof ApiError && (caught.status === 400 || caught.status === 429)
          ? caught.message
          : 'Could not reach the server. Check your connection and try again.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <form
      ref={formRef}
      className="sign-in-form"
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
      noValidate
    >
      {error && (
        <p className="sign-in-form__error" role="alert">
          <CircleAlert className="sign-in-form__error-icon" aria-hidden="true" />
          {error}
        </p>
      )}
      <div className="sign-in-form__fields">
        <TextField
          name="username"
          label="Email or username"
          placeholder=""
          value={username || null}
          onChange={(value) => setUsername(value ?? '')}
          readOnly={!!fixedUsername}
        />
        <FieldShell label="Password" htmlFor={passwordId}>
          <div className="sign-in-form__password">
            <Input
              id={passwordId}
              name="password"
              type={reveal ? 'text' : 'password'}
              autoComplete="current-password"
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
        {code !== null && (
          <FieldShell label="Code from your authenticator app" htmlFor={`${passwordId}-code`}>
            <Input
              id={`${passwordId}-code`}
              name="code"
              autoFocus
              autoComplete="one-time-code"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
          </FieldShell>
        )}
      </div>
      <div className={secondaryBelow ? 'sign-in-form__actions sign-in-form__actions--stacked' : 'sign-in-form__actions'}>
        {!secondaryBelow && secondaryAction}
        <Button type="submit" disabled={submitting} className="sign-in-form__submit h-[var(--control-height)]">
          {submitting ? 'Signing in…' : submitLabel}
        </Button>
        {secondaryBelow && secondaryAction}
      </div>
    </form>
  )
}
