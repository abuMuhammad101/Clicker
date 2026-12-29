import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ArrowLeft, ArrowRight, Check } from 'lucide-react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { ApiError, apiSend } from '@/lib/api'
import { renderListCell } from '@/fields/listRegistry'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import { fetchGuide, type Guide, type GuideStep } from '@/features/guide/guide'
import { QuickAdd, type Live } from '@/features/guide/QuickAdd'
import type { RecordEnvelope } from '@/types/record'
import { CompanyMap, hueOf, type MapLink, type MapOrbit, type MapThing } from './CompanyMap'
import type { PackOption, Workspace } from './workspace'
import './setup.css'

type Errors = Record<string, string[]>
type Question = 'name' | 'pack' | 'also' | 'noun' | 'steps' | 'parts'
type Phase = 'asking' | 'building' | 'filling' | 'ready'

const capital = (text: string) => text.slice(0, 1).toUpperCase() + text.slice(1)
/** How long each line of the build list waits before it ticks: the work is real, the pacing is for reading it. */
const TICK_MS = 420

function reducedMotion() {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}

/**
 * Setting the company up: one question at a time on the left, and on the right
 * a map of their company, holding only what they have answered so far (their
 * name, their word for one piece of work, its steps, then every real thing
 * they add, joined to what it belongs with). Then the real setup runs, each thing it did
 * ticks off, and the same page goes on to ask what only the owner knows
 * (their branches, what they sell, who works there), each answer a real record
 * the moment it is added. Every one of those can be skipped: the home page
 * carries on from wherever they stopped.
 *
 * Every question, option and preview line comes from GET /api/workspace/, so
 * a new pack appears here with no change. The page only posts what the server
 * already allowlists: {name, pack, also, noun, off, states}.
 */
export function SetupPage({ workspace, onDone }: { workspace: Workspace; onDone: (next: Workspace) => void }) {
  const [at, setAt] = useState<Question>('name')
  const [phase, setPhase] = useState<Phase>('asking')
  const [name, setName] = useState('')
  const [packKey, setPackKey] = useState<string | null>(null)
  const [noun, setNoun] = useState<string | null>(null)
  const [also, setAlso] = useState<string[]>([])
  const [off, setOff] = useState<string[]>([])
  const [steps, setSteps] = useState<Record<string, string>>({})
  const [errors, setErrors] = useState<Errors>({})
  const [ticked, setTicked] = useState(0)
  const [result, setResult] = useState<Workspace | null>(null)
  // What the owner adds once the company exists: the steps that ask a question, one at a time.
  const [guide, setGuide] = useState<Guide | null>(null)
  const [filling, setFilling] = useState(0)
  // What they have added in each list, newest first, and what is in the form now: the map shows both.
  const [records, setRecords] = useState<Record<string, RecordEnvelope[]>>({})
  const [lives, setLives] = useState<Record<string, Live>>({})
  const noteLive = useCallback((live: Live) => setLives((all) => ({ ...all, [live.route]: live })), [])
  const firstField = useRef<HTMLElement | null>(null)
  const pack = workspace.packs.find((option) => option.key === packKey) ?? null
  // Other ways of working that can run beside the chosen one. The core alone has nothing to add to.
  const extras = useMemo(
    () => (pack?.addable ? workspace.packs.filter((option) => option.addable && option.key !== pack.key) : []),
    [workspace.packs, pack],
  )
  const added = extras.filter((option) => also.includes(option.key))

  useEffect(() => {
    document.title = 'Set up · Clicker'
  }, [])

  // The questions this pack asks: a pack with no steps or no optional parts skips those.
  const questions = useMemo<Question[]>(() => {
    const list: Question[] = ['name', 'pack']
    if (!pack) return [...list, 'noun', 'steps']
    if (extras.length) list.push('also')
    if (pack.nouns.length > 1) list.push('noun')
    // Parts first: saying no to the pack's industry part changes the steps' starting names.
    if (pack.optional.length) list.push('parts')
    if (pack.steps.length) list.push('steps')
    return list
  }, [pack, extras])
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

  // A step's name before the company renames it: the pack's neutral one when its industry part is off.
  const neutral =
    Boolean(pack?.neutral_when_off && off.includes(pack.neutral_when_off)) ||
    Boolean(pack?.neutral_unless_noun && noun && noun !== pack.neutral_unless_noun)
  const startName = (s: { value: string; label: string }) => (neutral && pack?.neutral_states?.[s.value]) || s.label

  function choosePack(option: PackOption) {
    setPackKey(option.key)
    setNoun(option.nouns[0] ?? null)
    setAlso([])
    setOff([])
    setSteps({})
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
        .filter((s) => (steps[s.value] ?? '').trim() && steps[s.value].trim() !== startName(s))
        .map((s) => [s.value, steps[s.value].trim()]),
    )
    setPhase('building')
    setTicked(0)
    try {
      const next = await apiSend<Workspace>('POST', '/workspace/', {
        name: name.trim(),
        pack: pack.key,
        ...(also.length ? { also } : {}),
        ...(noun ? { noun } : {}),
        off,
        states: renamed,
      })
      setResult(next)
    } catch (error) {
      setPhase('asking')
      if (error instanceof ApiError && error.validation) {
        setErrors(error.validation)
        const back = (['name', 'pack', 'also', 'noun', 'steps', 'parts'] as const).find((q) =>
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
        `Adding ${[
          capital(many ?? pack.home_label ?? pack.label),
          ...(pack.parts ?? []).filter((p) => !p.home && !off.includes(p.model)).map((p) => (neutral && p.neutral_label) || p.label),
          ...added.flatMap((option) => (option.added ?? []).map((p) => p.label)),
        ].join(', ')}`,
        ...(pack.steps.length ? [`Setting the ${pack.steps.length} steps a ${one} moves through`] : []),
        ...(pack.roles?.length
          ? [`Creating roles: ${roleNames(pack, off, added).join(', ')}`]
          : []),
        ...(pack.top_role ? [`Making you the ${pack.top_role}`] : []),
      ]
    : []

  const asks = (guide?.steps ?? []).filter((step) => step.ask)
  const asking = phase === 'filling' ? asks[filling] : undefined

  /** The guide as the server counts it now. Without it, setup still finishes. */
  async function readGuide() {
    const next = await fetchGuide().catch(() => null)
    if (next) setGuide(next)
    return next
  }

  async function startFilling() {
    const next = await readGuide()
    setPhase(next?.steps.some((step) => step.ask) ? 'filling' : 'ready')
  }

  async function nextAsk() {
    // Read again first: the shelves to count are the products just added.
    await readGuide()
    if (filling < asks.length - 1) setFilling(filling + 1)
    else setPhase('ready')
  }

  /** Shown at once; the server's own count replaces it at the next question. */
  function noteAdded(step: GuideStep, record: RecordEnvelope) {
    setRecords((all) => ({ ...all, [step.route]: [record, ...(all[step.route] ?? [])] }))
    setGuide(
      (current) =>
        current && {
          ...current,
          steps: current.steps.map((s) =>
            s.route === step.route ? { ...s, count: s.count + 1, done: true, named: [record.display, ...s.named].slice(0, 8) } : s,
          ),
        },
    )
  }

  useEffect(() => {
    if (phase !== 'building') return
    if (reducedMotion()) {
      if (result) {
        setTicked(work.length)
        void startFilling()
      }
      return
    }
    // The last line waits for the server; every line before it ticks at reading pace.
    if (ticked < work.length - 1 || (result && ticked < work.length)) {
      const timer = window.setTimeout(() => setTicked((n) => n + 1), TICK_MS)
      return () => window.clearTimeout(timer)
    }
    if (result && ticked >= work.length) {
      const timer = window.setTimeout(() => void startFilling(), TICK_MS * 2)
      return () => window.clearTimeout(timer)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase, ticked, result, work.length])

  const built = (guide?.steps ?? []).filter((step) => step.ask && step.count > 0)
  const formError = (errors.form || errors.detail)?.[0]
  const doing = phase === 'building' ? work[Math.min(ticked, work.length - 1)] : null

  /** The question has been reached, so its answer (or its usual answer) may show. */
  const reached = (question: Question) => phase !== 'asking' || (questions.includes(question) && index >= questions.indexOf(question))
  const homePart = pack?.parts?.find((part) => part.home)
  const homeLabel = pack ? capital(many ?? homePart?.label ?? pack.label) : ''

  // The map. While the questions are about how work runs, its orbits are the lists that answers have
  // named; the company's own word sits on one wide enough to hold its steps.
  const planned: MapOrbit[] = []
  for (const option of added) {
    const main = option.added?.[0]
    if (main && main.model !== homePart?.model) planned.push({ key: main.model, label: main.label, icon: main.icon, things: [] })
  }
  if (pack && reached('parts'))
    for (const part of pack.parts ?? [])
      if (pack.optional.some((o) => o.model === part.model) && !off.includes(part.model))
        planned.push({ key: part.model, label: (neutral && part.neutral_label) || part.label, icon: part.icon, things: [] })
  // Two inside the steps' wide circle, the rest outside it.
  if (pack?.steps.length) planned.forEach((orbit, i) => (orbit.slot = i < 2 ? i : i + 1))
  if (pack && homePart)
    planned.unshift({
      key: homePart.model,
      label: homeLabel,
      icon: homePart.icon,
      at: true,
      ordered: true,
      slot: pack.steps.length ? 2 : undefined,
      things: reached('steps')
        ? pack.steps.map((s, i) => ({ key: s.value, name: (steps[s.value] ?? '').trim() || startName(s), step: i + 1 }))
        : [],
    })

  // Then each kind of thing they are asked for gets an orbit of its own. A count of things in places is
  // not a thing: it is the lines between them.
  const kinds = asks.filter((step) => !step.each)
  const counting = asks.find((step) => step.each && step.per && lives[step.route])
  const counted = counting ? countedLinks(counting, lives[counting.route]) : { links: [], totals: {} }
  const orbits: MapOrbit[] =
    phase === 'filling' || phase === 'ready'
      ? kinds
          .filter((step) => step.count > 0 || (phase === 'filling' && asks.indexOf(step) <= filling))
          .map((step) => ({
            key: modelOf(step),
            label: step.nouns,
            icon: step.icon,
            count: step.count,
            at: step === asking,
            things: thingsOf(step, records[step.route] ?? [], lives[step.route], step === asking, asking === counting ? counted.totals : {}),
          }))
      : planned
  const links: MapLink[] =
    phase === 'filling' || phase === 'ready'
      ? [
          // Only the place being counted stands out; the rest stay behind it.
          ...counted.links.map((link) => ({ ...link, quiet: asking !== counting || !link.here })).sort((a, b) => +b.quiet - +a.quiet),
          ...kinds.flatMap((step) => belongings(step, records[step.route] ?? [], lives[step.route])),
        ]
      : []
  const runsOn = planned.filter((orbit) => !orbits.some((other) => other.key === orbit.key)).map((orbit) => orbit.label)
  const askedHue = asking && !asking.each ? orbits.findIndex((orbit) => orbit.at) : 0

  return (
    <main className="setup">
      <div className="setup__side">
      <header className="setup__top">
        <BrandMark size={20} />
        {phase === 'asking' && (
          <span className="setup__count" aria-label={`Question ${index + 1} of ${questions.length}`}>
            {questions.map((q, i) => (
              <span key={q} className={cn('setup__dot', i <= index && 'setup__dot--on')} />
            ))}
          </span>
        )}
        {asking && (
          <span className="setup__count" aria-label={`Question ${filling + 1} of ${asks.length}`}>
            {asks.map((step, i) => (
              <span key={step.route} className={cn('setup__dot', i <= filling && 'setup__dot--on')} />
            ))}
          </span>
        )}
      </header>

      {phase === 'asking' && (
        <form className="setup__form" onSubmit={forward} noValidate>
          <div className="setup__question" key={at}>
            {at === 'name' && (
              <>
                <h1 className="setup__title">First, what’s your company called?</h1>
                <p className="setup__lead">A minute of questions, and Clicker will be shaped around how you already work.</p>
                <input
                  ref={(el) => {
                    firstField.current = el
                  }}
                  aria-label="Company name"
                  className={cn('setup__input', errors.name && 'setup__input--error')}
                  value={name}
                  maxLength={150}
                  autoComplete="organization"
                  placeholder="Company name"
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
                <h1 className="setup__title">What does a day at {company} look like?</h1>
                <p className="setup__lead">Pick the closest. Next, you’ll put it in your own words.</p>
                <fieldset className="setup__options" aria-label="How work runs">
                  {workspace.packs
                    .filter((option) => option.available)
                    .map((option, i) => (
                      <label key={option.key} className={cn('setup-option', packKey === option.key && 'setup-option--on')}>
                        <input
                          ref={(el) => {
                            if (i === 0 || packKey === option.key) firstField.current = el
                          }}
                          type="radio"
                          name="pack"
                          checked={packKey === option.key}
                          onChange={() => choosePack(option)}
                          className="setup__radio"
                        />
                        <ModelIcon name={option.icon} className="setup-option__icon" />
                        <span className="setup-option__text">
                          <span className="setup-option__name">{option.label}</span>
                          <span className="setup-option__hint">{option.fits.slice(0, 3).join(', ')}</span>
                        </span>
                        <Check className="setup-option__tick" aria-hidden />
                      </label>
                    ))}
                </fieldset>
                {workspace.packs.some((option) => !option.available) && (
                  <p className="setup__aside">
                    Soon:{' '}
                    {workspace.packs
                      .filter((option) => !option.available)
                      .map((option) => option.label)
                      .join(', ')}
                  </p>
                )}
                {errors.pack && <p className="setup__error">{errors.pack[0]}</p>}
              </>
            )}

            {at === 'also' && pack && (
              <>
                <h1 className="setup__title">Does {company} also work another way?</h1>
                <p className="setup__lead">Add it beside {pack.label.toLowerCase()}, or just continue.</p>
                <fieldset className="setup__options" aria-label="Also how work runs">
                  {extras.map((option, i) => (
                    <label key={option.key} className={cn('setup-option', also.includes(option.key) && 'setup-option--on')}>
                      <input
                        ref={(el) => {
                          if (i === 0) firstField.current = el
                        }}
                        type="checkbox"
                        checked={also.includes(option.key)}
                        onChange={(event) =>
                          setAlso((all) =>
                            event.target.checked ? [...all, option.key] : all.filter((key) => key !== option.key),
                          )
                        }
                        className="setup__radio"
                      />
                      <ModelIcon name={option.icon} className="setup-option__icon" />
                      <span className="setup-option__text">
                        <span className="setup-option__name">{option.label}</span>
                        <span className="setup-option__hint">{option.promise}</span>
                      </span>
                      <Check className="setup-option__tick" aria-hidden />
                    </label>
                  ))}
                </fieldset>
                {errors.also && <p className="setup__error">{errors.also[0]}</p>}
              </>
            )}

            {at === 'noun' && pack && (
              <>
                <h1 className="setup__title">At {company}, one piece of work is a…</h1>
                <p className="setup__lead">Your word goes on every list, button and message your team sees.</p>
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
                <h1 className="setup__title">How does a {one} move at {company}?</h1>
                <p className="setup__lead">We started you with the usual steps. Rename any to what your team says.</p>
                <ol className="setup__steps">
                  {pack.steps.map((s, i) => {
                    const value = steps[s.value] ?? startName(s)
                    return (
                      <li key={s.value}>
                        <input
                          ref={(el) => {
                            if (i === 0) firstField.current = el
                          }}
                          className="setup-step"
                          aria-label={`Step ${i + 1}, now called ${startName(s)}`}
                          value={value}
                          maxLength={40}
                          placeholder={startName(s)}
                          size={Math.max(4, (value || startName(s)).length)}
                          onChange={(event) => setSteps((all) => ({ ...all, [s.value]: event.target.value }))}
                        />
                      </li>
                    )
                  })}
                </ol>
                {errors.states && <p className="setup__error">{errors.states[0]}</p>}
              </>
            )}

            {at === 'parts' && pack && (
              <>
                <h1 className="setup__title">
                  {pack.optional.length === 1 ? pack.optional[0].question : 'Which of these do you use?'}
                </h1>
                <p className="setup__lead">If not, we’ll leave it out, so {company} only sees what it uses.</p>
                {pack.optional.map((part, n) => (
                  <fieldset key={part.model} className="setup__chips" aria-label={part.question}>
                    {pack.optional.length > 1 && <legend className="setup__legend">{part.question}</legend>}
                    {[true, false].map((yes) => {
                      const on = off.includes(part.model) !== yes
                      return (
                        <label key={String(yes)} className={cn('setup-chip', on && 'setup-chip--on')}>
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
                          {yes ? 'Yes' : 'No'}
                        </label>
                      )
                    })}
                  </fieldset>
                ))}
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
            {index > 0 && (
              <Button type="button" variant="ghost" onClick={back} aria-label="Back">
                <ArrowLeft aria-hidden />
              </Button>
            )}
            <Button type="submit" className="setup__go">
              {last ? 'Set up' : 'Continue'}
              <ArrowRight aria-hidden />
            </Button>
          </div>
        </form>
      )}

      {phase === 'building' && (
        <div className="setup__form" aria-live="polite">
          <div className="setup__question">
            <h1 className="setup__title">Shaping Clicker for {company}</h1>
            <p className="setup__lead setup__doing" key={doing}>
              {doing}
            </p>
          </div>
        </div>
      )}

      {asking && (
        <div className="setup__form">
          <div className="setup__question" key={asking.route}>
            <span className="setup__badge" style={hueOf(askedHue)} aria-hidden>
              <ModelIcon name={asking.icon} />
            </span>
            <h1 className="setup__title">{asking.ask}</h1>
            <p className="setup__lead">{asking.why}</p>
            <QuickAdd step={asking} onAdded={noteAdded} onLive={noteLive} onNext={() => void nextAsk()} />
          </div>
        </div>
      )}

      {phase === 'ready' && result && pack && (
        <div className="setup__form">
          <div className="setup__question">
            <h1 className="setup__title">{built.length ? `${company}, built by you` : `Welcome to your Clicker, ${company}`}</h1>
            {built.length > 0 && (
              <p className="setup__tally">
                {built.map((step) => (
                  <span key={step.route}>
                    <strong>{step.count}</strong> {step.count === 1 ? step.noun : step.nouns.toLowerCase()}
                  </span>
                ))}
              </p>
            )}
            <p className="setup__lead">
              It speaks your language now.
              {pack.steps[0]
                ? ` Every new ${one} starts at ${(steps[pack.steps[0].value] ?? '').trim() || startName(pack.steps[0])}.`
                : ''}
              {pack.top_role ? ` You’re the ${pack.top_role}.` : ''} Press <kbd>Ctrl</kbd> <kbd>K</kbd> to find anything.
            </p>
          </div>
          <div className="setup__foot">
            <Button type="button" className="setup__go" autoFocus onClick={() => onDone(result)}>
              See {company}
              <ArrowRight aria-hidden />
            </Button>
          </div>
        </div>
      )}
      </div>

      <div className="setup__stage">
        <CompanyMap
          company={name.trim()}
          about={orbits === planned ? undefined : runsOn.join(', ')}
          orbits={orbits}
          links={links}
          segments={reached('steps') ? pack?.steps.length : 0}
          progress={phase === 'building' ? ticked / Math.max(1, work.length) : phase === 'asking' ? 0 : 1}
          note={asking?.each && counted.links.length ? 'A thicker line is a bigger count.' : undefined}
        />
      </div>
    </main>
  )
}

/** The roles setup will create, in the names the company will read; a second pack adds its own. */
function roleNames(pack: PackOption, off: string[], added: PackOption[]) {
  const otherTops = new Set(added.map((option) => option.top_role).filter((role) => role !== pack.top_role))
  const roles = new Set([...(pack.roles ?? []), ...added.flatMap((option) => option.roles ?? [])])
  const renamed = pack.neutral_roles && off.includes(pack.neutral_roles.when_off) ? pack.neutral_roles.names : {}
  // A pack added later arrives in plain words, its roles included.
  const plain = Object.assign({}, ...added.map((option) => option.neutral_roles?.names ?? {}), renamed)
  return [...roles].filter((role) => !otherTops.has(role)).map((role) => plain[role] ?? role)
}

const modelOf = (step: { app_label: string; model: string }) => `${step.app_label}.${step.model}`
const blank = (value: unknown) => value == null || value === ''

/** The things of one kind on the map, oldest first, then the one being typed. */
function thingsOf(
  step: GuideStep,
  records: RecordEnvelope[],
  live: Live | undefined,
  at: boolean,
  totals: Record<string, string>,
): MapThing[] {
  const model = modelOf(step)
  // The fact worth showing is the last one asked for that isn't a link: a link is drawn as a line.
  const facts = (live?.names.slice(1) ?? []).filter((name) => live!.schema.fields[name].type !== 'many_to_one').reverse()
  const fact = (values: Record<string, unknown>) => {
    const name = facts.find((n) => !blank(values[n]))
    return name && live ? renderListCell({ schema: live.schema.fields[name], value: values[name], label: null }) : undefined
  }
  const things: MapThing[] = [...records].reverse().map((record) => {
    const key = `${model}:${record.id}`
    return { key, name: record.display, detail: totals[key] ?? fact(record.values) }
  })
  const typing = live && live.values[live.names[0]]
  if (at && live && !blank(typing)) things.push({ key: `${model}:draft`, name: String(typing), detail: fact(live.values), draft: true })
  return things
}

/** A record's links to other things on the map: a person's branch. */
function belongings(step: GuideStep, records: RecordEnvelope[], live?: Live): MapLink[] {
  if (!live) return []
  return records.flatMap((record) =>
    live.names.flatMap((name) => {
      const target = live.schema.fields[name].target
      const id = record.values[name]
      return target && !blank(id) ? [{ from: `${modelOf(target)}:${id}`, to: `${modelOf(step)}:${record.id}`, quiet: true }] : []
    }),
  )
}

/** What was counted where, as lines from each place to each thing, and what each thing adds up to. */
function countedLinks(step: GuideStep, live: Live): { links: (MapLink & { here: boolean })[]; totals: Record<string, string> } {
  const thing = live.schema.fields[step.each!.field]?.target
  const place = live.schema.fields[step.per!.field]?.target
  if (!thing || !place) return { links: [], totals: {} }
  const counts = Object.entries(live.values)
    .map(([key, value]) => ({ key, count: blank(value) ? 0 : Number(value) }))
    .filter(({ count }) => count > 0)
  const most = Math.max(...counts.map(({ count }) => count), 0)
  const sums: Record<string, number> = {}
  const links = counts.map(({ key, count }) => {
    const [where, what] = key.split(':')
    const to = `${modelOf(thing)}:${what}`
    sums[to] = (sums[to] ?? 0) + count
    return { from: `${modelOf(place)}:${where}`, to, weight: count / most, here: where === String(live.place ?? '') }
  })
  const unit = Object.fromEntries(step.each!.rows.map((row) => [`${modelOf(thing)}:${row.id}`, row.hint]))
  const totals = Object.fromEntries(
    Object.entries(sums).map(([key, sum]) => [key, `${sum.toLocaleString(undefined, { maximumFractionDigits: 3 })} ${unit[key] ?? ''}`.trim()]),
  )
  return { links, totals }
}
