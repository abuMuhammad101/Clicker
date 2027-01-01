/**
 * HomeDashboard: Clicker's home page. One file: component, data and styles.
 * Built on the `redesign/mercury` branch (what is live from `deploy/one-link`).
 *
 * WHERE IT GOES
 *   frontend/src/shell/HomeDashboard.tsx   (this file, as is)
 *
 * HOW TO WIRE IT (one file to edit)
 *   frontend/src/shell/AppShell.tsx
 *     - import { RecentsPage } from './RecentsPage'
 *     + import { HomeDashboard } from './HomeDashboard'
 *     In Page():
 *     - if (pathname === '/') return <RecentsPage user={user} apps={apps} guide={guide} onLabelChange={onLabelChange} />
 *     + if (pathname === '/') return <HomeDashboard user={user} apps={apps} guide={guide} onLabelChange={onLabelChange} />
 *   Then check: cd frontend && npx tsc -b && npm run lint && npm test
 *   (RecentsPage.tsx and WaitingForYou.tsx are then unused; delete them or keep them, nothing else imports them.)
 *
 * WHAT IT NEEDS
 *   No new packages and no backend change. It reads endpoints that already exist:
 *   /waiting/ (the server's own "next step is yours" list, which already applies
 *   grants, record rules and "whoever made it can't approve it"), /recents/, and
 *   /data/<app>/<model>/aggregate/ for the figures. The registry (passed in as
 *   `apps`) supplies what this person may create. Styles read tokens.css only,
 *   so light and dark both work, and reuse SummaryStrip for the figures.
 *
 * WHY IT KEEPS THE LAW
 *   Nothing here names a module, a model or a pack. Every section is derived:
 *   the figures are each model's own Schema.summaries (the same ones its list
 *   leads with, with the same click-through filters), the to-dos come from the
 *   workflow declarations through /waiting/, the "New …" buttons from the
 *   registry's can_create, ordered by the pack's home list, then what you used
 *   most recently. "Ask Clicker" hands the sentence to Command, like Ctrl K does.
 *
 * THE PSYCHOLOGY, IN ONE PARAGRAPH
 *   The sentence under the greeting answers the only question someone opening an
 *   ERP has: "is anything waiting on me?" When nothing is, the page says so and
 *   stays quiet (no red, no alarm tiles, no empty box asking for attention): calm
 *   is information too. When something is, the largest pile is named in words and
 *   listed first, verb first ("Approve 3 adjustments"), so there is one obvious
 *   next step rather than a wall of equal cards. At most four figures, one card
 *   split by hairlines (the Mercury rule), so numbers orient without competing with
 *   decisions: one money total from each list first, each named with its list.
 *   Zeros are muted, not hidden: a real zero still reads as a value.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { ArrowUp, ChevronRight, CircleCheck, CloudOff, Plus, RotateCw, Search } from 'lucide-react'
import { StatePanel } from '@/components/StatePanel'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { User } from '@/features/auth/authContext'
import { contextOf } from '@/features/command/CommandPanel'
import { say, setPanelOpen, startNew } from '@/features/command/session'
import { SummaryStrip } from '@/features/list-renderer/SummaryStrip'
import { useWorkspace } from '@/features/setup/workspace'
import { apiGet } from '@/lib/api'
import { Link } from '@/lib/Link'
import type { Summary } from '@/lib/listQuery'
import { organisation } from '@/lib/organisation'
import { navigate } from '@/lib/router'
import { viewingAs } from '@/lib/viewAs'
import { listPath, recordPath, RecordRef } from '@/records'
import { COMMAND_SHORTCUT, openCommandBar } from './commandBarEvents'
import type { RegistryApp, RegistryModel } from './useRegistry'
import { fetchWaiting, type WaitingGroup } from './waiting'

// ---------------------------------------------------------------------------
// Data
// ---------------------------------------------------------------------------

/** Mirrors backend/userstate/views.py's RecentsView. */
interface RecentItem {
  app_label: string
  app: string
  model: string
  model_label: string
  id: number
  display: string
  viewed_at: string
}

interface ModelEntry {
  app: RegistryApp
  model: RegistryModel
}

/** A figure, and the list it opens when clicked. */
interface HomeFigure {
  summary: Summary
  to: string | null
}

interface CreateAction {
  key: string
  label: string
  to: string
}

interface Snapshot {
  waiting: WaitingGroup[] | null
  recents: RecentItem[] | null
  figures: HomeFigure[]
  creates: CreateAction[]
}

type State =
  | { status: 'loading' }
  | { status: 'error' }
  | { status: 'ready'; snapshot: Snapshot; refreshing: boolean }

/** The most a home shows: the Mercury rule is four figures under the title. */
const MAX_FIGURES = 4
/** No one model takes the whole strip: the home is about the business, not one list. */
const FIGURES_PER_MODEL = 2
/** How many lists are asked for figures before the strip settles for fewer. */
const FIGURE_CANDIDATES = 10
const MAX_CREATES = 4
const MAX_WAITING = 6
const MAX_RECENTS = 8

/**
 * The last answer, for the life of the page load. Coming back home shows it at
 * once and refreshes behind it, so the page never blinks to skeletons on the way
 * back from a record. Keyed by the role being viewed as.
 */
let lastSnapshot: { key: string; snapshot: Snapshot } | null = null

const keyOf = (appLabel: string, model: string) => `${appLabel}.${model}`

function listLink(appLabel: string, model: string, filters: string[]) {
  const search = new URLSearchParams()
  for (const filter of filters) search.append('filter', filter)
  const query = search.toString()
  const path = listPath({ app_label: appLabel, model })
  return query ? `${path}?${query}` : path
}

/**
 * The order the home leans on: the pack's own home list, then the lists you
 * opened most recently, then the registry's order.
 */
function rankModels(entries: ModelEntry[], home: string | null | undefined, recents: RecentItem[] | null) {
  const recency = new Map<string, number>()
  recents?.forEach((item, index) => {
    const key = keyOf(item.app_label, item.model)
    if (!recency.has(key)) recency.set(key, index)
  })
  const rank = (entry: ModelEntry, index: number) => {
    if (home && entry.model.route === home) return -1
    return recency.get(keyOf(entry.app.app_label, entry.model.model)) ?? 1000 + index
  }
  return entries
    .map((entry, index) => ({ entry, rank: rank(entry, index) }))
    .sort((a, b) => a.rank - b.rank)
    .map(({ entry }) => entry)
}

/** A total of money: what an owner reads first on a home (owed to them, owed by them, in the bank). */
const isMoneyTotal = (summary: Summary) => summary.type === 'currency' && summary.aggregate === 'sum'

/**
 * "Supplier bills · Overdue", not "Overdue": on the home a figure sits beside other lists'
 * figures, so it says whose it is. A label that already names its list ("Invoices") stays.
 */
function homeLabel(entry: ModelEntry, summary: Summary) {
  const label = summary.label.toLowerCase()
  const names = [entry.model.label, entry.model.label_singular].map((name) => name.toLowerCase())
  return names.some((name) => label.includes(name)) ? summary.label : `${entry.model.label} · ${summary.label}`
}

async function loadFigures(ranked: ModelEntry[]): Promise<HomeFigure[]> {
  const candidates = ranked.filter((entry) => entry.model.nav !== false).slice(0, FIGURE_CANDIDATES)
  // Asked side by side; read in rank order, so the strip is stable however the answers arrive.
  const answers = await Promise.all(
    candidates.map((entry) =>
      apiGet<{ summaries: Summary[] }>(`/data/${entry.app.app_label}/${entry.model.model}/aggregate/`)
        .then(({ summaries }) => summaries)
        .catch(() => [] as Summary[]),
    ),
  )
  const picked: { entry: ModelEntry; summary: Summary; order: number }[] = []
  const taken = new Set<string>()
  const perModel = new Map<string, number>()
  const take = (entry: ModelEntry, summary: Summary, order: number) => {
    const model = keyOf(entry.app.app_label, entry.model.model)
    const key = `${model}.${summary.key}`
    if (picked.length >= MAX_FIGURES || taken.has(key) || (perModel.get(model) ?? 0) >= FIGURES_PER_MODEL) return
    taken.add(key)
    perModel.set(model, (perModel.get(model) ?? 0) + 1)
    picked.push({ entry, summary, order })
  }
  // First one money total from each list, so the strip spans the business (money in, money out, money held)
  // before any list gets a second figure. Then the rest, in each list's own order. An average is never a
  // home figure: it describes a list, not the business.
  candidates.forEach((entry, index) => {
    const money = answers[index].find(isMoneyTotal)
    if (money) take(entry, money, index)
  })
  candidates.forEach((entry, index) => {
    for (const summary of answers[index]) if (summary.aggregate !== 'avg') take(entry, summary, index)
  })
  picked.sort((a, b) => a.order - b.order)
  return picked.map(({ entry, summary }) => ({
    summary: {
      ...summary,
      key: `${keyOf(entry.app.app_label, entry.model.model)}.${summary.key}`,
      label: homeLabel(entry, summary),
      // The list's own icon, so two lists' "Overdue" never look alike; the figure keeps its tone.
      icon: entry.model.icon ?? summary.icon ?? null,
    },
    to: summary.filter.length > 0 ? listLink(entry.app.app_label, entry.model.model, summary.filter) : null,
  }))
}

async function loadSnapshot(apps: RegistryApp[], home: string | null | undefined): Promise<Snapshot> {
  const entries: ModelEntry[] = apps.flatMap((app) => app.models.map((model) => ({ app, model })))
  const [waiting, recents] = await Promise.all([
    fetchWaiting().catch(() => null),
    apiGet<{ results: RecentItem[] }>('/recents/')
      .then(({ results }) => results)
      .catch(() => null),
  ])
  const ranked = rankModels(entries, home, recents)
  const figures = await loadFigures(ranked)
  const creates: CreateAction[] = viewingAs()
    ? []
    : ranked
        .filter((entry) => entry.model.can_create && entry.model.nav !== false)
        .slice(0, MAX_CREATES)
        .map((entry) => ({
          key: keyOf(entry.app.app_label, entry.model.model),
          label: `New ${entry.model.label_singular.toLowerCase()}`,
          to: recordPath({ app_label: entry.app.app_label, model: entry.model.model, id: 'new' }),
        }))
  return { waiting, recents, figures, creates }
}

function useHomeSnapshot(apps: RegistryApp[] | null, home: string | null | undefined) {
  const cacheKey = viewingAs() ?? ''
  const [state, setState] = useState<State>(() =>
    lastSnapshot && lastSnapshot.key === cacheKey
      ? { status: 'ready', snapshot: lastSnapshot.snapshot, refreshing: true }
      : { status: 'loading' },
  )
  const [attempt, setAttempt] = useState(0)
  const generation = useRef(0)

  useEffect(() => {
    if (!apps) return
    const gen = ++generation.current
    loadSnapshot(apps, home)
      .then((snapshot) => {
        if (generation.current !== gen) return
        if (snapshot.waiting === null && snapshot.recents === null) {
          // Neither of the page's own answers came back: the server is out of reach.
          setState((current) => (current.status === 'ready' ? { ...current, refreshing: false } : { status: 'error' }))
          return
        }
        lastSnapshot = { key: cacheKey, snapshot }
        setState({ status: 'ready', snapshot, refreshing: false })
      })
      .catch(() => generation.current === gen && setState({ status: 'error' }))
  }, [apps, home, attempt, cacheKey])

  const retry = useCallback(() => {
    setState((current) => (current.status === 'ready' ? { ...current, refreshing: true } : { status: 'loading' }))
    setAttempt((n) => n + 1)
  }, [])
  return { state, retry }
}

// ---------------------------------------------------------------------------
// Page
// ---------------------------------------------------------------------------

export function HomeDashboard({
  user,
  apps,
  guide,
  onLabelChange,
}: {
  user: User
  apps: RegistryApp[] | null
  /** The owner's guide while the company is being built. */
  guide?: ReactNode
  onLabelChange: (label: string | null) => void
}) {
  const home = useWorkspace()?.home
  const { state, retry } = useHomeSnapshot(apps, home)

  useEffect(() => {
    onLabelChange('Home')
    return () => onLabelChange(null)
  }, [onLabelChange])

  return <HomeView user={user} apps={apps} home={home} guide={guide} state={state} onRetry={retry} />
}

/** The page for a given state: no fetching, so it can be drawn from any snapshot. */
function HomeView({
  user,
  apps,
  home,
  guide,
  state,
  onRetry: retry,
}: {
  user: User
  apps: RegistryApp[] | null
  home?: string | null
  guide?: ReactNode
  state: State
  onRetry: () => void
}) {
  const [showAllWaiting, setShowAllWaiting] = useState(false)
  const snapshot = state.status === 'ready' ? state.snapshot : null
  const today = useMemo(() => todayLine(), [])
  const models = useMemo(() => apps?.flatMap((app) => app.models) ?? [], [apps])
  const firstModel = models.find((model) => model.route === home) ?? models.find((model) => model.nav !== false) ?? null
  const waiting = snapshot?.waiting ?? []
  const shownWaiting = showAllWaiting ? waiting : waiting.slice(0, MAX_WAITING)
  const singularOf = (appLabel: string, model: string) =>
    apps?.find((app) => app.app_label === appLabel)?.models.find((entry) => entry.model === model)?.label_singular
  const figureLinks = useMemo(() => new Map(snapshot?.figures.map((figure) => [figure.summary.key, figure.to])), [snapshot])

  return (
    <div className="home-dash" aria-busy={state.status === 'loading' || (state.status === 'ready' && state.refreshing)}>
      <style href="clicker-home-dashboard" precedence="default">
        {CSS}
      </style>

      <header className="home-dash__head">
        <p className="home-dash__date">{today}</p>
        <h1 className="home-dash__greeting">
          {greeting()}, {firstName(user.display_name)}
        </h1>
        {snapshot?.waiting ? (
          <p className="home-dash__status" role="status">
            {statusSentence(snapshot.waiting, singularOf)}
          </p>
        ) : state.status === 'loading' ? (
          <Skeleton className="home-dash__status-skeleton" />
        ) : null}
      </header>

      {!viewingAs() && <AskBox />}

      {snapshot && snapshot.creates.length > 0 && (
        <nav className="home-dash__creates" aria-label="Start something">
          {snapshot.creates.map((action) => (
            <Button key={action.key} asChild variant="outline" className="home-dash__create h-[var(--control-height)]">
              <Link to={action.to}>
                <Plus aria-hidden />
                {action.label}
              </Link>
            </Button>
          ))}
        </nav>
      )}

      {guide && <div className="home-dash__guide">{guide}</div>}

      {state.status === 'error' ? (
        <StatePanel
          icon={CloudOff}
          tone="danger"
          title="Your home page couldn’t load"
          message="Clicker couldn’t reach its server. Nothing was changed."
        >
          <Button variant="outline" onClick={retry} className="h-[var(--control-height)]">
            Try again
          </Button>
        </StatePanel>
      ) : (
        <>
          {(!snapshot || snapshot.figures.length > 0) && (
            <SummaryStrip
              summaries={snapshot ? snapshot.figures.map((figure) => figure.summary) : null}
              loading={!snapshot}
              slots={MAX_FIGURES}
              onApply={(summary) => {
                const to = figureLinks.get(summary.key)
                if (to) navigate(to)
              }}
            />
          )}

          <div className="home-dash__grid">
            <section className="home-dash__section" aria-labelledby="home-waiting">
              <h2 id="home-waiting" className="home-dash__heading">
                Waiting for you
                {waiting.length > 0 && <span className="home-dash__badge">{total(waiting)}</span>}
              </h2>
              {!snapshot ? (
                <RowsSkeleton rows={4} />
              ) : snapshot.waiting === null ? (
                <p className="home-dash__quiet">
                  Your to-dos couldn’t load.{' '}
                  <button type="button" className="home-dash__retry" onClick={retry}>
                    <RotateCw aria-hidden />
                    Try again
                  </button>
                </p>
              ) : waiting.length === 0 ? (
                <div className="home-dash__calm">
                  <CircleCheck className="home-dash__calm-icon" aria-hidden />
                  <div>
                    <p className="home-dash__calm-title">Nothing is waiting for you</p>
                    <p className="home-dash__quiet">
                      When a record needs a step only you can take, it gathers here, the biggest pile first.
                    </p>
                  </div>
                </div>
              ) : (
                <ul className="home-dash__rows">
                  {shownWaiting.map((group) => (
                    <li key={`${group.app_label}.${group.model}.${group.action}`}>
                      <WaitingRow group={group} singular={singularOf(group.app_label, group.model)} />
                    </li>
                  ))}
                  {waiting.length > MAX_WAITING && (
                    <li>
                      <button
                        type="button"
                        className="home-dash__row home-dash__more"
                        onClick={() => setShowAllWaiting((open) => !open)}
                        aria-expanded={showAllWaiting}
                      >
                        {showAllWaiting ? 'Show fewer' : `Show ${waiting.length - MAX_WAITING} more`}
                      </button>
                    </li>
                  )}
                </ul>
              )}
            </section>

            <section className="home-dash__section" aria-labelledby="home-recents">
              <h2 id="home-recents" className="home-dash__heading">
                Pick up where you left off
              </h2>
              {!snapshot ? (
                <RowsSkeleton rows={5} />
              ) : snapshot.recents === null ? (
                <p className="home-dash__quiet">
                  Your recent records couldn’t load.{' '}
                  <button type="button" className="home-dash__retry" onClick={retry}>
                    <RotateCw aria-hidden />
                    Try again
                  </button>
                </p>
              ) : snapshot.recents.length === 0 ? (
                <div className="home-dash__calm">
                  <div>
                    <p className="home-dash__quiet">The records you open will show up here, newest first.</p>
                    {firstModel && !guide && (
                      <Button asChild variant="outline" className="home-dash__calm-action h-[var(--control-height)]">
                        <Link to={firstModel.route}>Browse {firstModel.label.toLowerCase()}</Link>
                      </Button>
                    )}
                  </div>
                </div>
              ) : (
                <ul className="home-dash__rows" aria-label="Recently viewed records">
                  {snapshot.recents.slice(0, MAX_RECENTS).map((item) => (
                    <li key={`${item.app_label}.${item.model}.${item.id}`}>
                      <RecordRef
                        model={{ app_label: item.app_label, model: item.model }}
                        id={item.id}
                        className="home-dash__row home-dash__link"
                      >
                        <span className="home-dash__lead" title={item.display}>
                          {item.display}
                        </span>
                        <span className="home-dash__tag">{item.model_label}</span>
                        <time
                          className="home-dash__when"
                          dateTime={item.viewed_at}
                          title={new Date(item.viewed_at).toLocaleString()}
                        >
                          {relativeTime(item.viewed_at)}
                        </time>
                      </RecordRef>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  )
}

/** "Approve 3 adjustments", then the first of them by name, as a way straight in. */
function WaitingRow({ group, singular }: { group: WaitingGroup; singular?: string }) {
  const first = group.records[0]
  const others = group.count - 1
  return (
    <div className="home-dash__row home-dash__waiting">
      <span className="home-dash__count">{group.count.toLocaleString('en')}</span>
      <Link to={listPath({ app_label: group.app_label, model: group.model })} className="home-dash__lead home-dash__lead-link">
        {waitingTitle(group, singular)}
      </Link>
      {first && (
        <span className="home-dash__records">
          <RecordRef model={{ app_label: group.app_label, model: group.model }} id={first.id} className="home-dash__record">
            {first.display}
          </RecordRef>
          {others > 0 && <span className="home-dash__muted"> and {others.toLocaleString('en')} more</span>}
        </span>
      )}
      <ChevronRight className="home-dash__chevron" aria-hidden />
    </div>
  )
}

/** A sentence for Command, from the home page: the same hand-off as Ctrl K's "ask". */
function AskBox() {
  const [text, setText] = useState('')
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const said = text.trim()
    if (!said) return
    startNew()
    setPanelOpen(true)
    void say(said, contextOf('/'))
    setText('')
  }
  return (
    <form className="home-dash__ask" onSubmit={submit} role="search" aria-label="Ask Clicker">
      <input
        className="home-dash__ask-input"
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder="Say what you need, and see what will change before anything does"
        aria-label="Say what you need"
        autoComplete="off"
      />
      <div className="home-dash__ask-foot">
        <button type="button" className="home-dash__ask-find" onClick={openCommandBar}>
          <Search aria-hidden />
          Find anything
          <kbd className="home-dash__kbd">{COMMAND_SHORTCUT}</kbd>
        </button>
        <Button type="submit" size="icon" className="home-dash__ask-send" disabled={!text.trim()} aria-label="Ask">
          <ArrowUp aria-hidden />
        </Button>
      </div>
    </form>
  )
}

function RowsSkeleton({ rows }: { rows: number }) {
  return (
    <div className="home-dash__rows" aria-hidden="true">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="home-dash__row">
          <Skeleton className="h-3" style={{ width: `${62 - (i % 3) * 12}%` }} />
          <Skeleton className="ml-auto h-3 w-14" />
        </div>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Words
// ---------------------------------------------------------------------------

const total = (groups: WaitingGroup[]) => groups.reduce((sum, group) => sum + group.count, 0)

/** "Approve 3 adjustments", "Post 1 bill": the step first, then how much of it. */
function waitingTitle(group: WaitingGroup, singular?: string) {
  const noun = (group.count === 1 && singular ? singular : group.label).toLowerCase()
  return `${group.action} ${group.count.toLocaleString('en')} ${noun}`
}

/** The one sentence that says whether anything needs you. */
function statusSentence(groups: WaitingGroup[], singularOf: (appLabel: string, model: string) => string | undefined) {
  if (groups.length === 0) return 'Nothing needs you right now.'
  const first = groups[0]
  const lead = waitingTitle(first, singularOf(first.app_label, first.model))
  const steps = total(groups)
  if (groups.length === 1) return `One thing is waiting for you: ${lead.charAt(0).toLowerCase()}${lead.slice(1)}.`
  return `${steps.toLocaleString('en')} steps are waiting for you. The biggest: ${lead.charAt(0).toLowerCase()}${lead.slice(1)}.`
}

/** The hour in the organisation's time zone, like every other "today" in Clicker. */
function orgHour() {
  try {
    return Number(
      new Intl.DateTimeFormat('en-GB', { hour: 'numeric', hourCycle: 'h23', timeZone: organisation().time_zone }).format(
        new Date(),
      ),
    )
  } catch {
    return new Date().getHours()
  }
}

function greeting() {
  const hour = orgHour()
  return hour < 5 ? 'Still up' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'
}

/** "Thursday 31 December", in the organisation's time zone. */
function todayLine() {
  try {
    return new Intl.DateTimeFormat('en-GB', {
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      timeZone: organisation().time_zone,
    }).format(new Date())
  } catch {
    return ''
  }
}

function firstName(displayName: string) {
  return displayName.trim().split(/\s+/)[0] || displayName
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ['year', 365 * 24 * 3600],
  ['month', 30 * 24 * 3600],
  ['day', 24 * 3600],
  ['hour', 3600],
  ['minute', 60],
]

const relative = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

function relativeTime(iso: string) {
  const seconds = (new Date(iso).getTime() - Date.now()) / 1000
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return relative.format(Math.round(seconds / size), unit)
  }
  return 'just now'
}

// ---------------------------------------------------------------------------
// Styles: tokens.css only. The page is white; whitespace separates sections and a
// hairline separates rows. No box around a list, no shadow, nothing moves on its own.
// ---------------------------------------------------------------------------

const CSS = `
.home-dash {
  max-width: var(--content-max);
  margin-inline: auto;
  padding: var(--space-11) var(--page-gutter) var(--space-10);
}

.home-dash__date {
  margin: 0 0 var(--space-3);
  font-size: var(--text-sm);
  color: var(--text-muted);
}

/* The one loud thing on the screen, in the one voice that's only used here. */
.home-dash__greeting {
  margin: 0;
  font-family: var(--font-display);
  font-size: var(--text-display);
  font-weight: var(--weight-normal);
  line-height: 1.1;
  letter-spacing: -0.01em;
  color: var(--text);
}

.home-dash__status {
  margin: var(--space-4) 0 0;
  font-size: var(--text-md);
  color: var(--text-secondary);
}

.home-dash__status-skeleton {
  margin-top: var(--space-5);
  height: 12px;
  width: 300px;
  max-width: 100%;
}

/* Ask: a quiet field that doesn't compete with the greeting until it's used. */
.home-dash__ask {
  margin: var(--space-8) 0 0;
  border: 1px solid var(--border-control);
  border-radius: var(--radius-lg);
  background: var(--surface);
  transition: border-color var(--duration-instant) var(--ease);
}

.home-dash__ask:hover { border-color: var(--border-control-hover); }

.home-dash__ask:focus-within {
  border-color: var(--focus-ring);
  box-shadow: var(--focus-halo);
}

.home-dash__ask-input {
  display: block;
  width: 100%;
  padding: var(--space-5) var(--space-6) var(--space-2);
  border: 0;
  background: transparent;
  font: inherit;
  font-size: var(--text-md);
  color: var(--text);
  outline: none;
}

.home-dash__ask-input::placeholder { color: var(--text-muted); }

.home-dash__ask-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-4);
  padding: var(--space-3) var(--space-4) var(--space-3) var(--space-5);
}

.home-dash__ask-find {
  display: inline-flex;
  align-items: center;
  gap: var(--space-3);
  height: var(--control-height);
  padding: 0 var(--space-3);
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  font: inherit;
  font-size: var(--text-sm);
  color: var(--text-secondary);
  cursor: pointer;
  transition: background-color var(--duration-instant) var(--ease), color var(--duration-instant) var(--ease);
}

.home-dash__ask-find:hover { background: var(--surface-hover); color: var(--text); }
.home-dash__ask-find svg { width: 14px; height: 14px; }

.home-dash__kbd {
  padding: 0 var(--space-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-family: var(--font-sans);
  font-size: var(--text-micro);
  color: var(--text-muted);
}

.home-dash__ask-send { width: var(--control-height); height: var(--control-height); }

.home-dash__creates {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-4);
  margin: var(--space-5) 0 0;
}

.home-dash__guide { margin: var(--space-8) 0 0; }

.home-dash .summary-strip { margin: var(--space-9) 0 0; }

.home-dash__grid {
  display: grid;
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr);
  gap: var(--space-10);
  align-items: start;
  margin: var(--space-9) 0 0;
}

@media (max-width: 1100px) {
  .home-dash__grid { grid-template-columns: minmax(0, 1fr); gap: var(--space-9); }
}

@media (max-width: 720px) {
  .home-dash { padding-top: var(--space-9); }
}

.home-dash__section { min-width: 0; }

.home-dash__heading {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin: 0 0 var(--space-3);
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  color: var(--text);
}

.home-dash__badge,
.home-dash__count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  min-width: 24px;
  height: 22px;
  padding: 0 var(--space-2);
  border-radius: var(--radius-sm);
  background: var(--surface-sunken);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
  font-variant-numeric: tabular-nums;
  color: var(--text-secondary);
}

/* The first pile, the one the sentence above names, carries the accent: one obvious next step. */
.home-dash__rows > li:first-child .home-dash__count {
  background: var(--accent-subtle);
  color: var(--accent);
}

.home-dash__rows {
  margin: 0;
  padding: 0;
  list-style: none;
  border-top: 1px solid var(--border);
}

.home-dash__row {
  display: flex;
  align-items: center;
  gap: var(--space-5);
  width: 100%;
  min-height: var(--row-height);
  padding: 0 var(--space-3);
  border: 0;
  border-bottom: 1px solid var(--row-border);
  background: transparent;
  font: inherit;
  font-size: var(--text-sm);
  color: var(--text);
  text-align: left;
  text-decoration: none;
}

.home-dash__link,
.home-dash__waiting,
.home-dash__more {
  transition: background-color var(--duration-instant) var(--ease), box-shadow var(--duration-instant) var(--ease);
}

.home-dash__link:hover,
.home-dash__waiting:hover {
  background: var(--row-hover);
  box-shadow: inset 3px 0 0 var(--accent);
}

.home-dash__link:focus-visible,
.home-dash__lead-link:focus-visible,
.home-dash__record:focus-visible,
.home-dash__retry:focus-visible,
.home-dash__ask-find:focus-visible,
.home-dash__more:focus-visible {
  outline: 2px solid var(--focus-ring);
  outline-offset: -2px;
}

/* What the row is about is its strongest text, and it is read whole before anything beside it. */
.home-dash__lead {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--text);
}

.home-dash__waiting .home-dash__lead { flex: 0 1 auto; }

.home-dash__lead-link { text-decoration: none; }
.home-dash__lead-link:hover { color: var(--accent); }

.home-dash__records {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}

.home-dash__record {
  color: var(--text-secondary);
  text-decoration: none;
}

.home-dash__record:hover { color: var(--accent); text-decoration: underline; }

.home-dash__muted { color: var(--text-muted); }

.home-dash__tag {
  flex: none;
  max-width: 40%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}

.home-dash__when {
  flex: none;
  min-width: 88px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--text-muted);
}

.home-dash__chevron {
  flex: none;
  width: 14px;
  height: 14px;
  margin-left: auto;
  color: var(--text-muted);
}

.home-dash__more {
  justify-content: center;
  color: var(--text-secondary);
  cursor: pointer;
}

.home-dash__more:hover { background: var(--row-hover); color: var(--text); }

/* Calm: a quiet mark and one sentence on the page itself; no box asking to be looked at. */
.home-dash__calm {
  display: flex;
  align-items: flex-start;
  gap: var(--space-4);
  padding: var(--space-6) var(--space-3);
  border-top: 1px solid var(--border);
}

.home-dash__calm-icon {
  flex: none;
  width: 18px;
  height: 18px;
  margin-top: 1px;
  color: var(--positive);
}

.home-dash__calm-title {
  margin: 0 0 var(--space-1);
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
  color: var(--text);
}

.home-dash__quiet {
  margin: 0;
  max-width: 440px;
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.home-dash__calm-action { margin-top: var(--space-5); }

.home-dash__retry {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: 0;
  border: 0;
  background: none;
  font: inherit;
  color: var(--accent);
  cursor: pointer;
}

.home-dash__retry svg { width: 12px; height: 12px; }

@media (prefers-reduced-motion: reduce) {
  .home-dash *, .home-dash *::before, .home-dash *::after { transition: none !important; }
}
`

/** For tests only: the derivations behind the page, without the page. */
export const homeDashboardInternals = { loadSnapshot, rankModels, statusSentence, waitingTitle, HomeView }
