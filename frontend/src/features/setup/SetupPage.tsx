import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check, Search } from 'lucide-react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { ApiError, apiSend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import type { PackOption, Workspace } from './workspace'
import './setup.css'

type Errors = Record<string, string[]>
type Question = 'name' | 'pack' | 'noun' | 'steps' | 'parts'
type Phase = 'asking' | 'building' | 'ready'

const capital = (text: string) => text.slice(0, 1).toUpperCase() + text.slice(1)
/** How long each line of the build list waits before it ticks: the work is real, the pacing is for reading it. */
const TICK_MS = 260

function reducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

/**
 * Setting the company up: one question at a time, with Clicker assembling
 * itself beside the questions as they are answered (the company's name in
 * the sidebar, the pack's lists, the company's word for one piece of work,
 * the steps it moves through). Then the real setup runs, each thing it did
 * ticks off, and the person lands in the list they just named.
 *
 * Every question, option and preview line comes from GET /api/workspace/, so
 * a new pack appears here with no change. The page only posts what the server
 * already allowlists: {name, pack, noun, off, states}.
 */
export function SetupPage({ workspace, onDone }: { workspace: Workspace; onDone: (next: Workspace) => void }) {
  const [at, setAt] = useState<Question>('name')
  const [phase, setPhase] = useState<Phase>('asking')
  const [name, setName] = useState('')
  const [packKey, setPackKey] = useState<string | null>(null)
  const [noun, setNoun] = useState<string | null>(null)
  const [off, setOff] = useState<string[]>([])
  const [steps, setSteps] = useState<Record<string, string>>({})
  const [errors, setErrors] = useState<Errors>({})
  const [ticked, setTicked] = useState(0)
  const [result, setResult] = useState<Workspace | null>(null)
  const firstField = useRef<HTMLElement | null>(null)
  const pack = workspace.packs.find((option) => option.key === packKey) ?? null

  useEffect(() => {
    document.title = 'Set up · Clicker'
  }, [])

  // The questions this pack asks: a pack with no steps or no optional parts skips those.
  const questions = useMemo<Question[]>(() => {
    const list: Question[] = ['name', 'pack']
    if (!pack) return [...list, 'noun', 'steps']
    if (pack.nouns.length > 1) list.push('noun')
    if (pack.steps.length) list.push('steps')
    if (pack.optional.length) list.push('parts')
    return list
  }, [pack])
  const index = questions.indexOf(at)
  const last = index === questions.length - 1

  // Each new question puts the cursor where the answer goes.
  useEffect(() => {
    if (phase === 'asking') firstField.current?.focus()
  }, [at, phase])

  const company = name.trim() || 'Your company'
  const nounIndex = pack && noun ? pack.nouns.indexOf(noun) : -1
  const one = noun ?? 'piece of work'
  const many = (pack?.plurals?.[nounIndex] ?? (noun ? `${noun}s` : null)) || null
  const stepLabels = pack ? pack.steps.map((s) => (steps[s.value] ?? '').trim() || s.label) : []
  const offLabels = pack?.parts?.filter((part) => off.includes(part.model)).map((part) => part.label) ?? []

  function choosePack(option: PackOption) {
    setPackKey(option.key)
    setNoun(option.nouns[0] ?? null)
    setOff([])
    setSteps(Object.fromEntries(option.steps.map((s) => [s.value, s.label])))
    setErrors({})
  }

  function check(question: Question): Errors {
    if (question === 'name' && !name.trim()) return { name: ['Give the company a name.'] }
    if (question === 'pack' && !pack) return { pack: ['Choose the one closest to how your work runs.'] }
    return {}
  }

  function forward(event: React.FormEvent) {
    event.preventDefault()
    const local = check(at)
    setErrors(local)
    if (Object.keys(local).length) return
    if (last) void build()
    else setAt(questions[index + 1])
  }

  function back() {
    setErrors({})
    if (index > 0) setAt(questions[index - 1])
  }

  async function build() {
    if (!pack) return
    const renamed = Object.fromEntries(
      pack.steps
        .filter((s) => (steps[s.value] ?? '').trim() && steps[s.value].trim() !== s.label)
        .map((s) => [s.value, steps[s.value].trim()]),
    )
    setPhase('building')
    setTicked(0)
    try {
      const next = await apiSend<Workspace>('POST', '/workspace/', {
        name: name.trim(),
        pack: pack.key,
        ...(noun ? { noun } : {}),
        off,
        states: renamed,
      })
      setResult(next)
    } catch (error) {
      setPhase('asking')
      if (error instanceof ApiError && error.validation) {
        setErrors(error.validation)
        const back = (['name', 'pack', 'noun', 'steps', 'parts'] as const).find((q) =>
          q === 'steps' ? error.validation?.states : q === 'parts' ? error.validation?.off : error.validation?.[q],
        )
        if (back && questions.includes(back)) setAt(back)
      } else setErrors({ form: [error instanceof Error ? error.message : 'Something went wrong. Try again.'] })
    }
  }

  // What the setup really does, in the order it does it: the list ticks while the
  // request runs and finishes only once the server has answered.
  const work = pack
    ? [
        `Naming the workspace ${company}`,
        `Adding ${[capital(many ?? pack.label), ...(pack.parts ?? []).filter((p) => !p.home && !off.includes(p.model)).map((p) => p.label)].join(', ')}`,
        ...(pack.steps.length ? [`Setting the ${pack.steps.length} steps a ${one} moves through`] : []),
        ...(pack.roles?.length ? [`Creating roles: ${pack.roles.join(', ')}`] : []),
        ...(pack.top_role ? [`Making you the ${pack.top_role}`] : []),
      ]
    : []

  useEffect(() => {
    if (phase !== 'building') return
    if (reducedMotion()) {
      if (result) {
        setTicked(work.length)
        setPhase('ready')
      }
      return
    }
    // The last line waits for the server; every line before it ticks at reading pace.
    if (ticked < work.length - 1 || (result && ticked < work.length)) {
      const timer = window.setTimeout(() => setTicked((n) => n + 1), TICK_MS)
      return () => window.clearTimeout(timer)
    }
    if (result && ticked >= work.length) {
      const timer = window.setTimeout(() => setPhase('ready'), TICK_MS * 2)
      return () => window.clearTimeout(timer)
    }
  }, [phase, ticked, result, work.length])

  const formError = (errors.form || errors.detail)?.[0]

  return (
    <main className="setup">
      <section className="setup__ask">
        <header className="setup__brand">
          <BrandMark size={24} />
          <span>Clicker</span>
        </header>

        {phase === 'asking' && (
          <form className="setup__form" onSubmit={forward} noValidate>
            <div className="setup__progress" aria-label={`Question ${index + 1} of ${questions.length}`}>
              {questions.map((q, i) => (
                <span key={q} className={cn('setup__progress-bar', i <= index && 'setup__progress-bar--on')} />
              ))}
              <span className="setup__count">
                {index + 1} of {questions.length}
              </span>
            </div>

            <div className="setup__question" key={at}>
              {at === 'name' && (
                <>
                  <h1 className="setup__title">What’s your company called?</h1>
                  <p className="setup__lead">
                    A few quick questions, and Clicker will be set up the way your team already works. You can change
                    any answer later.
                  </p>
                  <input
                    ref={(el) => {
                      firstField.current = el
                    }}
                    id="setup-name"
                    aria-label="Company name"
                    className={cn('setup__input setup__input--hero', errors.name && 'setup__input--error')}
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
                </>
              )}

              {at === 'pack' && (
                <>
                  <h1 className="setup__title">How does work run at {company}?</h1>
                  <p className="setup__lead">
                    Pick the closest. It decides the lists your team opens, the steps work moves through and the roles
                    people hold.
                  </p>
                  <fieldset
                    className="setup__packs"
                    aria-label="How work runs"
                    aria-describedby={errors.pack ? 'setup-pack-error' : undefined}
                  >
                    {workspace.packs.filter((option) => option.available).map((option, i) => (
                      <label
                        key={option.key}
                        className={cn(
                          'setup-pack',
                          packKey === option.key && 'setup-pack--chosen',
                          !option.available && 'setup-pack--later',
                        )}
                      >
                        <input
                          ref={(el) => {
                            if (i === 0 || packKey === option.key) firstField.current = el
                          }}
                          type="radio"
                          name="pack"
                          value={option.key}
                          disabled={!option.available}
                          checked={packKey === option.key}
                          onChange={() => choosePack(option)}
                          className="setup__radio"
                        />
                        <span className="setup-pack__icon">
                          <ModelIcon name={option.icon} />
                        </span>
                        <span className="setup-pack__body">
                          <span className="setup-pack__name">
                            {option.label}
                            {!option.available && <span className="setup-pack__soon">Coming soon</span>}
                          </span>
                          <span className="setup-pack__promise">{option.promise}</span>
                          <span className="setup-pack__fits">{option.fits.join(' · ')}</span>
                        </span>
                        <span className="setup-pack__tick" aria-hidden>
                          <Check />
                        </span>
                      </label>
                    ))}
                  </fieldset>
                  {workspace.packs.some((option) => !option.available) && (
                    <p className="setup__soon">
                      Coming soon:{' '}
                      {workspace.packs
                        .filter((option) => !option.available)
                        .map((option) => option.label)
                        .join(' · ')}
                    </p>
                  )}
                  {errors.pack && (
                    <p id="setup-pack-error" className="setup__error">
                      {errors.pack[0]}
                    </p>
                  )}
                </>
              )}

              {at === 'noun' && pack && (
                <>
                  <h1 className="setup__title">What does your team call one of them?</h1>
                  <p className="setup__lead">
                    Clicker will use your word everywhere: the sidebar, lists, buttons and the sentences under them.
                  </p>
                  <fieldset className="setup__chips" aria-label="One piece of work is called">
                    {pack.nouns.map((option, i) => (
                      <label key={option} className={cn('setup-chip', noun === option && 'setup-chip--on')}>
                        <input
                          ref={(el) => {
                            if (noun === option || (!noun && i === 0)) firstField.current = el
                          }}
                          type="radio"
                          name="noun"
                          checked={noun === option}
                          onChange={() => setNoun(option)}
                          className="setup__radio"
                        />
                        {capital(option)}
                      </label>
                    ))}
                  </fieldset>
                  {errors.noun && <p className="setup__error">{errors.noun[0]}</p>}
                </>
              )}

              {at === 'steps' && pack && (
                <>
                  <h1 className="setup__title">How does a {one} move?</h1>
                  <p className="setup__lead">
                    These are its steps, in order. Rename any of them to what your team says.
                  </p>
                  <ol className="setup__path">
                    {pack.steps.map((s, i) => (
                      <li key={s.value} className="setup__path-step">
                        <span className="setup__path-dot" aria-hidden>
                          {i + 1}
                        </span>
                        <input
                          ref={(el) => {
                            if (i === 0) firstField.current = el
                          }}
                          className="setup__input setup__input--step"
                          aria-label={`Step ${i + 1}, now called ${s.label}`}
                          value={steps[s.value] ?? ''}
                          maxLength={40}
                          placeholder={s.label}
                          onChange={(event) => setSteps((all) => ({ ...all, [s.value]: event.target.value }))}
                        />
                      </li>
                    ))}
                  </ol>
                  {errors.states && <p className="setup__error">{errors.states[0]}</p>}
                </>
              )}

              {at === 'parts' && pack && (
                <>
                  <h1 className="setup__title">
                    {pack.optional.length === 1 ? pack.optional[0].question : 'Which of these do you use?'}
                  </h1>
                  <p className="setup__lead">
                    Say no and it won’t appear for anyone. You can switch it back on later.
                  </p>
                  {pack.optional.map((part, n) => {
                    const label = pack.parts?.find((p) => p.model === part.model)
                    return (
                      <fieldset key={part.model} className="setup__answer" aria-label={part.question}>
                        {pack.optional.length > 1 && <legend className="setup__label">{part.question}</legend>}
                        {[true, false].map((yes) => {
                          const on = off.includes(part.model) !== yes
                          return (
                            <label key={String(yes)} className={cn('setup-yes', on && 'setup-yes--on')}>
                              <input
                                ref={(el) => {
                                  if (n === 0 && on) firstField.current = el
                                }}
                                type="radio"
                                name={part.model}
                                checked={on}
                                onChange={() =>
                                  setOff((all) =>
                                    yes ? all.filter((m) => m !== part.model) : [...new Set([...all, part.model])],
                                  )
                                }
                                className="setup__radio"
                              />
                              <span className="setup-yes__word">{yes ? 'Yes' : 'No'}</span>
                              <span className="setup-yes__then">
                                {yes
                                  ? `Keep ${label?.label ?? 'it'} in the sidebar`
                                  : `Leave ${label?.label ?? 'it'} out`}
                              </span>
                            </label>
                          )
                        })}
                      </fieldset>
                    )
                  })}
                  {errors.off && <p className="setup__error">{errors.off[0]}</p>}
                </>
              )}
            </div>

            {formError && (
              <p className="setup__error" role="alert">
                {formError}
              </p>
            )}

            <div className="setup__foot">
              <Button type="submit" className="setup__go">
                {last ? `Set up ${company}` : 'Continue'}
                <ArrowRight aria-hidden />
              </Button>
              {index > 0 ? (
                <Button type="button" variant="ghost" onClick={back}>
                  <ArrowLeft aria-hidden />
                  Back
                </Button>
              ) : (
                <span className="setup__note">
                  Press <kbd>Enter</kbd> to continue
                </span>
              )}
            </div>
          </form>
        )}

        {phase === 'building' && (
          <div className="setup__form" aria-live="polite">
            <div className="setup__question">
              <h1 className="setup__title">Setting up {company}</h1>
              <p className="setup__lead">This takes a moment. Here’s what Clicker is doing.</p>
              <ul className="setup__work">
                {work.map((line, i) => (
                  <li key={line} className={cn('setup__work-line', i < ticked && 'setup__work-line--done')}>
                    <span className="setup__work-mark" aria-hidden>
                      {i < ticked ? <Check /> : <span className="setup__work-dot" />}
                    </span>
                    {line}
                    <span className="sr-only">{i < ticked ? ' (done)' : ' (waiting)'}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}

        {phase === 'ready' && result && pack && (
          <div className="setup__form">
            <div className="setup__question setup__ready">
              <span className="setup__ready-mark" aria-hidden>
                <Check />
              </span>
              <h1 className="setup__title">{company} is ready</h1>
              <p className="setup__lead">
                Your team opens Clicker to {capital(many ?? pack.label)}
                {pack.top_role ? `, and you’re the ${pack.top_role}` : ''}. Everything you chose can be changed later.
              </p>
              <dl className="setup__summary">
                <div>
                  <dt>One piece of work</dt>
                  <dd>{capital(one)}</dd>
                </div>
                {stepLabels.length > 0 && (
                  <div>
                    <dt>Its steps</dt>
                    <dd>
                      {stepLabels.length > 4
                        ? `${stepLabels.slice(0, 3).join(', ')} and ${stepLabels.length - 3} more`
                        : stepLabels.join(' → ')}
                    </dd>
                  </div>
                )}
                {offLabels.length > 0 && (
                  <div>
                    <dt>Left out</dt>
                    <dd>{offLabels.join(', ')}</dd>
                  </div>
                )}
              </dl>
              <div className="setup__foot">
                <Button type="button" className="setup__go" autoFocus onClick={() => onDone(result)}>
                  Open {capital(many ?? pack.label)}
                  <ArrowRight aria-hidden />
                </Button>
              </div>
              <p className="setup__next">
                Next, bring your list in from a spreadsheet with <strong>Import</strong>, and invite your team from{' '}
                <strong>Team</strong>. Press <kbd>Ctrl</kbd> <kbd>K</kbd> any time to find anything.
              </p>
            </div>
          </div>
        )}
      </section>

      <Preview
        company={company}
        named={Boolean(name.trim())}
        pack={pack}
        many={many}
        one={noun}
        steps={stepLabels}
        off={off}
        at={phase === 'asking' ? at : 'done'}
      />
    </main>
  )
}

/**
 * A small, flat copy of the app the team will open, drawn from the answers so
 * far: the reciprocity of the page (every answer visibly lands somewhere).
 * Bars stand in for rows, so nothing here can be mistaken for real data.
 */
function Preview({
  company,
  named,
  pack,
  many,
  one,
  steps,
  off,
  at,
}: {
  company: string
  named: boolean
  pack: PackOption | null
  many: string | null
  one: string | null
  steps: string[]
  off: string[]
  at: Question | 'done'
}) {
  const parts = (pack?.parts ?? []).filter((part) => !off.includes(part.model))
  const title = capital(many ?? pack?.label ?? 'Your work')
  const homeIcon = pack?.parts?.find((part) => part.home)?.icon ?? pack?.icon ?? null
  const rows = [0, 1, 2, 3, 4]
  const widths = ['62%', '48%', '71%', '55%', '40%']

  return (
    <aside className="setup__stage" aria-label="A preview of what your team will see">
      <div className={cn('setup-app', `setup-app--at-${at}`)}>
        <nav className="setup-app__side">
          <div className="setup-app__company" key={`c-${company}`} data-fresh={named || undefined}>
            <span className="setup-app__initial">{company.slice(0, 1).toUpperCase()}</span>
            <span className="setup-app__company-name">{company}</span>
          </div>
          <div className="setup-app__nav">
            <span className="setup-app__item">
              <Search aria-hidden /> Search
            </span>
          </div>
          {pack ? (
            <div className="setup-app__nav" key={`p-${pack.key}`} data-fresh>
              <span className="setup-app__group">{pack.group ?? pack.label}</span>
              {parts.map((part) =>
                part.home ? (
                  <span
                    key={part.model}
                    className="setup-app__item setup-app__item--on"
                    data-fresh={at === 'noun' || undefined}
                  >
                    <ModelIcon name={part.icon} /> <span key={title}>{title}</span>
                  </span>
                ) : (
                  <span key={part.model} className="setup-app__item">
                    <ModelIcon name={part.icon} /> {part.label}
                  </span>
                ),
              )}
            </div>
          ) : (
            <div className="setup-app__nav" aria-hidden>
              <span className="setup-app__bar" style={{ width: '54%' }} />
              <span className="setup-app__bar" style={{ width: '68%' }} />
              <span className="setup-app__bar" style={{ width: '46%' }} />
            </div>
          )}
        </nav>

        <div className="setup-app__main">
          <div className="setup-app__head" key={`h-${title}`} data-fresh={Boolean(pack) || undefined}>
            <span className="setup-app__title">
              <ModelIcon name={homeIcon} />
              {title}
            </span>
            {pack && <span className="setup-app__new">New {one ?? 'record'}</span>}
          </div>
          {pack && steps.length > 0 && (
            <div className="setup-app__tabs" key={`t-${steps.join('|')}`} data-fresh={at === 'steps' || undefined}>
              <span className="setup-app__tab setup-app__tab--on">All</span>
              {steps.slice(0, 4).map((step) => (
                <span key={step} className="setup-app__tab">
                  {step}
                </span>
              ))}
            </div>
          )}
          <div className="setup-app__rows">
            {rows.map((row) => (
              <div key={row} className="setup-app__row">
                <span className="setup-app__bar setup-app__bar--strong" style={{ width: widths[row] }} />
                {pack && steps.length > 0 ? (
                  <span className="setup-app__chip">{steps[row % steps.length]}</span>
                ) : (
                  <span className="setup-app__bar" style={{ width: '18%' }} />
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
      <p className="setup__stage-note">
        {pack ? 'This is what your team will see. It changes as you answer.' : 'Your answers build this as you go.'}
      </p>
    </aside>
  )
}
