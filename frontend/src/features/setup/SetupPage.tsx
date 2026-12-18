import { useEffect, useState } from 'react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { ApiError, apiSend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import type { PackOption, Workspace } from './workspace'
import './setup.css'

type Errors = Record<string, string[]>

/**
 * Setting the company up, in two steps: a name and the pack it runs, then the
 * company's own words (what one piece of work is called, the steps it goes
 * through, the parts it doesn't use). Shown instead of the app to someone who
 * may set it up, while nothing is chosen. Every option comes from the server,
 * so a new pack appears here with no change.
 */
export function SetupPage({ workspace, onDone }: { workspace: Workspace; onDone: (next: Workspace) => void }) {
  const [step, setStep] = useState<1 | 2>(1)
  const [name, setName] = useState('')
  const [packKey, setPackKey] = useState<string | null>(null)
  const [noun, setNoun] = useState<string | null>(null)
  const [off, setOff] = useState<string[]>([])
  const [steps, setSteps] = useState<Record<string, string>>({})
  const [errors, setErrors] = useState<Errors>({})
  const [saving, setSaving] = useState(false)
  const pack = workspace.packs.find((option) => option.key === packKey) ?? null

  useEffect(() => {
    document.title = 'Set up · Clicker'
  }, [])

  function choosePack(option: PackOption) {
    setPackKey(option.key)
    setNoun(option.nouns[0] ?? null)
    setOff([])
    setSteps(Object.fromEntries(option.steps.map((s) => [s.value, s.label])))
  }

  function next(event: React.FormEvent) {
    event.preventDefault()
    const local: Errors = {}
    if (!name.trim()) local.name = ['Give the company a name.']
    if (!pack) local.pack = ['Choose the pack closest to how your work runs.']
    setErrors(local)
    if (!Object.keys(local).length) setStep(2)
  }

  async function finish(event: React.FormEvent) {
    event.preventDefault()
    if (!pack) return
    const renamed = Object.fromEntries(
      pack.steps.filter((s) => (steps[s.value] ?? '').trim() && steps[s.value].trim() !== s.label).map((s) => [s.value, steps[s.value].trim()]),
    )
    setSaving(true)
    try {
      onDone(
        await apiSend<Workspace>('POST', '/workspace/', {
          name: name.trim(),
          pack: pack.key,
          ...(noun ? { noun } : {}),
          off,
          states: renamed,
        }),
      )
    } catch (error) {
      setSaving(false)
      if (error instanceof ApiError && error.validation) {
        setErrors(error.validation)
        if (error.validation.name || error.validation.pack) setStep(1)
      } else setErrors({ form: [error instanceof Error ? error.message : 'Something went wrong. Try again.'] })
    }
  }

  const one = noun ?? 'record'
  const formError = (errors.form || errors.detail)?.[0]

  return (
    <main className="setup">
      <form className="setup__frame" onSubmit={step === 1 ? next : finish} noValidate>
        <div className="setup__brand">
          <BrandMark size={24} />
          <span>Clicker</span>
          <span className="setup__count">Step {step} of 2</span>
        </div>

        {step === 1 ? (
          <>
            <h1 className="setup__title">Set up your company</h1>
            <p className="setup__lead">
              Pick the pack closest to how your work runs. It decides what your team sees first, the steps work goes
              through and the roles people hold. Next, you’ll put it in your own words.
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
                    packKey === option.key && 'setup-pack--chosen',
                    !option.available && 'setup-pack--later',
                  )}
                >
                  <input
                    type="radio"
                    name="pack"
                    value={option.key}
                    disabled={!option.available}
                    checked={packKey === option.key}
                    onChange={() => choosePack(option)}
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
          </>
        ) : (
          pack && (
            <div className="setup__words">
              <div>
                <h1 className="setup__title">Put it in your words</h1>
                <p className="setup__lead">
                  Clicker will use these everywhere: the sidebar, lists, buttons and the sentences under them. You can
                  change them later.
                </p>

                <fieldset className="setup__q">
                  <legend className="setup__label">What do you call one piece of work?</legend>
                  <div className="setup__chips">
                    {pack.nouns.map((option) => (
                      <label key={option} className={cn('setup-chip', noun === option && 'setup-chip--on')}>
                        <input
                          type="radio"
                          name="noun"
                          checked={noun === option}
                          onChange={() => setNoun(option)}
                          className="setup-pack__radio"
                        />
                        {option[0].toUpperCase() + option.slice(1)}
                      </label>
                    ))}
                  </div>
                  {errors.noun && <p className="setup__error">{errors.noun[0]}</p>}
                </fieldset>

                {pack.steps.length > 0 && (
                  <fieldset className="setup__q">
                    <legend className="setup__label">The steps a {one} goes through</legend>
                    <p className="setup__hint">Rename any step to what your team says.</p>
                    <ol className="setup__steps">
                      {pack.steps.map((s, index) => (
                        <li key={s.value}>
                          <span className="setup__step-no">{index + 1}</span>
                          <input
                            className="setup__input setup__input--step"
                            aria-label={`Name for the step now called ${s.label}`}
                            value={steps[s.value] ?? ''}
                            maxLength={40}
                            placeholder={s.label}
                            onChange={(event) => setSteps((all) => ({ ...all, [s.value]: event.target.value }))}
                          />
                        </li>
                      ))}
                    </ol>
                    {errors.states && <p className="setup__error">{errors.states[0]}</p>}
                  </fieldset>
                )}

                {pack.optional.map((part) => (
                  <fieldset key={part.model} className="setup__q">
                    <legend className="setup__label">{part.question}</legend>
                    <div className="setup__chips">
                      {[true, false].map((yes) => (
                        <label
                          key={String(yes)}
                          className={cn('setup-chip', off.includes(part.model) !== yes && 'setup-chip--on')}
                        >
                          <input
                            type="radio"
                            name={part.model}
                            checked={off.includes(part.model) !== yes}
                            onChange={() =>
                              setOff((all) => (yes ? all.filter((m) => m !== part.model) : [...new Set([...all, part.model])]))
                            }
                            className="setup-pack__radio"
                          />
                          {yes ? 'Yes' : 'No'}
                        </label>
                      ))}
                    </div>
                  </fieldset>
                ))}
              </div>

              <aside className="setup__preview" aria-label="What your team will see">
                <p className="setup__preview-title">{name.trim() || 'Your company'} on Clicker</p>
                <p className="setup__preview-label">Your team opens Clicker to</p>
                <p className="setup__preview-steps">
                  {noun ? `${noun[0].toUpperCase()}${noun.slice(1)}s` : pack.label}
                </p>
                <p className="setup__preview-label">A {one} moves through</p>
                <p className="setup__preview-steps">
                  {pack.steps.map((s) => (steps[s.value] ?? '').trim() || s.label).join(' → ')}
                </p>
                {off.length > 0 && (
                  <>
                    <p className="setup__preview-label">Switched off</p>
                    <p className="setup__preview-steps">{off.length} part{off.length > 1 ? 's' : ''} you don’t use</p>
                  </>
                )}
              </aside>
            </div>
          )
        )}

        {formError && (
          <p className="setup__error" role="alert">
            {formError}
          </p>
        )}

        <div className="setup__foot">
          {step === 2 ? (
            <Button type="button" variant="ghost" onClick={() => setStep(1)}>
              Back
            </Button>
          ) : (
            <span className="setup__note">Your data stays in this company’s own database.</span>
          )}
          <Button type="submit" disabled={saving} className="h-[var(--control-height-lg)] px-5">
            {step === 1 ? 'Continue' : saving ? 'Setting up…' : 'Set up'}
          </Button>
        </div>
      </form>
    </main>
  )
}
