import { useEffect, useState } from 'react'
import QRCode from 'qrcode'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { FieldShell } from '@/fields/shared/FieldShell'
import { apiGet, apiSend, ApiError } from '@/lib/api'
import './auth.css'

type Step =
  | { at: 'loading' }
  | { at: 'off' }
  | { at: 'scan'; secret: string; image: string }
  | { at: 'codes'; codes: string[] }
  | { at: 'on' }

/** Turning two-step sign-in on or off for one's own account. */
export function TwoStepDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const [step, setStep] = useState<Step>({ at: 'loading' })
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!open) return
    setStep({ at: 'loading' })
    setPassword('')
    setCode('')
    setError(null)
    apiGet<{ enabled: boolean }>('/auth/two-step/')
      .then(({ enabled }) => setStep({ at: enabled ? 'on' : 'off' }))
      .catch(() => setError('Could not reach the server.'))
  }, [open])

  async function run(action: () => Promise<Step>) {
    setBusy(true)
    setError(null)
    try {
      setStep(await action())
      setPassword('')
      setCode('')
    } catch (problem) {
      const fields = problem instanceof ApiError ? Object.values(problem.validation ?? {}).flat() : []
      setError(fields[0] ?? (problem instanceof ApiError ? problem.message : 'Could not reach the server.'))
    } finally {
      setBusy(false)
    }
  }

  const start = () =>
    run(async () => {
      const { secret, uri } = await apiSend<{ secret: string; uri: string }>('POST', '/auth/two-step/start/', { password })
      return { at: 'scan', secret, image: await QRCode.toDataURL(uri, { margin: 2, width: 184 }) }
    })
  const confirm = () =>
    run(async () => {
      const { recovery_codes } = await apiSend<{ recovery_codes: string[] }>('POST', '/auth/two-step/confirm/', { code })
      return { at: 'codes', codes: recovery_codes }
    })
  const disable = () =>
    run(async () => {
      await apiSend('POST', '/auth/two-step/disable/', { password, code })
      return { at: 'off' }
    })

  const field = (label: string, value: string, set: (value: string) => void, type = 'text') => (
    <FieldShell label={label} htmlFor={`two-step-${label}`}>
      <Input
        id={`two-step-${label}`}
        type={type}
        autoComplete={type === 'password' ? 'current-password' : 'one-time-code'}
        value={value}
        onChange={(event) => set(event.target.value)}
      />
    </FieldShell>
  )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Two-step sign-in</DialogTitle>
          <DialogDescription>
            {step.at === 'scan'
              ? 'Scan this with an authenticator app, then enter the six digits it shows.'
              : step.at === 'codes'
                ? 'It’s on. Keep these recovery codes somewhere safe: each signs you in once if you lose your phone. They aren’t shown again.'
                : step.at === 'on'
                  ? 'It’s on. To turn it off, enter your password and a code.'
                  : 'Signing in will ask for a code from your phone as well as your password.'}
          </DialogDescription>
        </DialogHeader>
        {error && <p className="sign-in-form__error" role="alert">{error}</p>}
        <form
          className="two-step"
          onSubmit={(event) => {
            event.preventDefault()
            if (step.at === 'off') void start()
            else if (step.at === 'scan') void confirm()
            else if (step.at === 'on') void disable()
            else onOpenChange(false)
          }}
        >
          {step.at === 'scan' && (
            <>
              <img className="two-step__qr" src={step.image} alt="QR code for your authenticator app" />
              <p className="two-step__key">
                Or type this key: <code>{step.secret}</code>
              </p>
              {field('Code', code, setCode)}
            </>
          )}
          {step.at === 'codes' && (
            <ul className="two-step__codes">
              {step.codes.map((value) => (
                <li key={value}>{value}</li>
              ))}
            </ul>
          )}
          {(step.at === 'off' || step.at === 'on') && field('Password', password, setPassword, 'password')}
          {step.at === 'on' && field('Code', code, setCode)}
          {step.at !== 'loading' && (
            <Button type="submit" disabled={busy} className="h-[var(--control-height)] self-end">
              {step.at === 'off' ? 'Set up' : step.at === 'scan' ? 'Turn on' : step.at === 'on' ? 'Turn off' : 'Done'}
            </Button>
          )}
        </form>
      </DialogContent>
    </Dialog>
  )
}
