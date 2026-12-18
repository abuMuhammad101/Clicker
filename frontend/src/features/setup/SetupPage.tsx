import { useEffect, useState } from 'react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { ApiError, apiSend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import type { Workspace } from './workspace'
import './setup.css'

/**
 * Setting the company up: a name and the pack it runs, chosen once. Shown
 * instead of the app to someone who may set it up, while nothing is chosen.
 * Packs come from the server, so a new pack appears here with no change.
 */
export function SetupPage({ workspace, onDone }: { workspace: Workspace; onDone: (next: Workspace) => void }) {
  const [name, setName] = useState('')
  const [pack, setPack] = useState<string | null>(null)
  const [errors, setErrors] = useState<Record<string, string[]>>({})
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    document.title = 'Set up · Clicker'
  }, [])

  async function submit(event: React.FormEvent) {
    event.preventDefault()
    const local: Record<string, string[]> = {}
    if (!name.trim()) local.name = ['Give the company a name.']
    if (!pack) local.pack = ['Choose the pack closest to how your work runs.']
    setErrors(local)
    if (Object.keys(local).length) return
    setSaving(true)
    try {
      onDone(await apiSend<Workspace>('POST', '/workspace/', { name: name.trim(), pack }))
    } catch (error) {
      setSaving(false)
      if (error instanceof ApiError && error.validation) setErrors(error.validation)
      else setErrors({ form: [error instanceof Error ? error.message : 'Something went wrong. Try again.'] })
    }
  }

  return (
    <main className="setup">
      <form className="setup__frame" onSubmit={submit} noValidate>
        <div className="setup__brand">
          <BrandMark size={24} />
          <span>Clicker</span>
        </div>
        <h1 className="setup__title">Set up your company</h1>
        <p className="setup__lead">
          Pick the pack closest to how your work runs. It decides what your team sees first, the steps work goes
          through and the roles people hold. You choose it once.
        </p>

        <label className="setup__label" htmlFor="setup-name">
          Company name
        </label>
        <input
          id="setup-name"
          className={cn('setup__input', errors.name && 'setup__input--error')}
          value={name}
          maxLength={150}
          autoComplete="organization"
          placeholder="e.g. Harbour Gate Clearing"
          aria-invalid={Boolean(errors.name)}
          aria-describedby={errors.name ? 'setup-name-error' : undefined}
          onChange={(event) => setName(event.target.value)}
        />
        {errors.name && (
          <p id="setup-name-error" className="setup__error">
            {errors.name[0]}
          </p>
        )}

        <fieldset className="setup__packs" aria-describedby={errors.pack ? 'setup-pack-error' : undefined}>
          <legend className="setup__label">Pack</legend>
          {workspace.packs.map((option) => (
            <label
              key={option.key}
              className={cn(
                'setup-pack',
                pack === option.key && 'setup-pack--chosen',
                !option.available && 'setup-pack--later',
              )}
            >
              <input
                type="radio"
                name="pack"
                value={option.key}
                disabled={!option.available}
                checked={pack === option.key}
                onChange={() => setPack(option.key)}
                className="setup-pack__radio"
              />
              <span className="setup-pack__head">
                <span className="setup-pack__icon">
                  <ModelIcon name={option.icon} />
                </span>
                <span className="setup-pack__name">{option.label}</span>
                {!option.available && <span className="setup-pack__soon">Coming soon</span>}
              </span>
              <span className="setup-pack__promise">{option.promise}</span>
              <span className="setup-pack__fits">{option.fits.join(' · ')}</span>
            </label>
          ))}
        </fieldset>
        {errors.pack && (
          <p id="setup-pack-error" className="setup__error">
            {errors.pack[0]}
          </p>
        )}
        {(errors.form || errors.detail) && (
          <p className="setup__error" role="alert">
            {(errors.form || errors.detail)[0]}
          </p>
        )}

        <div className="setup__foot">
          <span className="setup__note">Your data stays in this company’s own database.</span>
          <Button type="submit" disabled={saving} className="h-[var(--control-height-lg)] px-5">
            {saving ? 'Setting up…' : 'Set up'}
          </Button>
        </div>
      </form>
    </main>
  )
}
