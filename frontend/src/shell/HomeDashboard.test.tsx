import { describe, expect, it, vi } from 'vitest'
import type { RegistryApp } from './useRegistry'

const responses = new Map<string, unknown>()
const asked: string[] = []
vi.mock('@/lib/api', () => ({
  apiGet: vi.fn(async (path: string) => {
    asked.push(path)
    for (const [prefix, body] of responses) if (path.startsWith(prefix)) return body
    throw new Error(`unexpected ${path}`)
  }),
}))
vi.mock('@/lib/viewAs', () => ({ viewingAs: () => null }))
// The page's links, Command and the router need a browser; these tests check what the page says and points at.
vi.mock('@/lib/Link', () => ({ Link: ({ to, children }: { to: string; children: unknown }) => <a href={to}>{children as never}</a> }))
vi.mock('@/lib/router', () => ({ navigate: vi.fn() }))
vi.mock('@/records', async () => {
  const paths = await vi.importActual<typeof import('@/records/paths')>('@/records/paths')
  return { ...paths, RecordRef: ({ children }: { children: unknown }) => <a>{children as never}</a> }
})
vi.mock('@/features/command/session', () => ({ say: vi.fn(), setPanelOpen: vi.fn(), startNew: vi.fn() }))
vi.mock('@/features/command/CommandPanel', () => ({ contextOf: () => null }))
vi.mock('@/features/setup/workspace', () => ({ useWorkspace: () => null }))
vi.mock('./commandBarEvents', () => ({ COMMAND_SHORTCUT: 'Ctrl K', openCommandBar: vi.fn() }))

const { homeDashboardInternals: home } = await import('./HomeDashboard')

const apps: RegistryApp[] = [
  {
    app_label: 'billing',
    label: 'Billing',
    models: [
      { model: 'bill', label: 'Bills', label_singular: 'Bill', route: '/billing/bill', icon: 'receipt', can_create: true },
      { model: 'adjustment', label: 'Adjustments', label_singular: 'Adjustment', route: '/billing/adjustment', icon: 'scale', can_create: false },
      { model: 'allocation', label: 'Allocations', label_singular: 'Allocation', route: '/billing/allocation', nav: false, can_create: true },
    ],
  },
  { app_label: 'core', label: 'Contacts', models: [{ model: 'contact', label: 'Contacts', label_singular: 'Contact', route: '/core/contact', can_create: true }] },
]

const summary = (key: string, label: string, value: string, filter: string[] = []) =>
  ({ key, label, aggregate: 'sum', type: 'currency', value, filter }) as const

const waiting = [
  { app_label: 'billing', model: 'adjustment', label: 'Adjustments', action: 'Approve', count: 3, records: [{ id: 9, display: 'ADJ-0009', state: 'Requested' }] },
  { app_label: 'billing', model: 'bill', label: 'Bills', action: 'Post', count: 1, records: [{ id: 4, display: 'BILL-0004', state: 'Draft' }] },
]
const recents = [
  { app_label: 'core', model: 'contact', app: 'Contacts', model_label: 'Contact', id: 1, display: 'Federal Steel', viewed_at: new Date().toISOString() },
]

function serve() {
  responses.clear()
  asked.length = 0
  responses.set('/waiting/', { groups: waiting })
  responses.set('/recents/', { results: recents })
  responses.set('/data/billing/bill/aggregate/', {
    summaries: [
      summary('outstanding', 'Outstanding', '3332400.00', ['state:in:posted']),
      summary('overdue', 'Overdue', '0.00', ['payment_status:in:overdue']),
      summary('collected', 'Collected this month', '845300.00'),
    ],
  })
  responses.set('/data/billing/adjustment/aggregate/', { summaries: [] })
  responses.set('/data/core/contact/aggregate/', { summaries: [summary('owed', 'Owed to us', '120000.00', ['owed:gte:0.01'])] })
}

const singular = (appLabel: string, model: string) =>
  apps.find((a) => a.app_label === appLabel)?.models.find((m) => m.model === model)?.label_singular

describe('words', () => {
  it('puts the step first and counts it in the right number', () => {
    expect(home.waitingTitle(waiting[0], 'Adjustment')).toBe('Approve 3 adjustments')
    expect(home.waitingTitle(waiting[1], 'Bill')).toBe('Post 1 bill')
  })

  it('says calm plainly, and names the biggest pile when there is one', () => {
    expect(home.statusSentence([], singular)).toBe('Nothing needs you right now.')
    expect(home.statusSentence([waiting[1]], singular)).toBe('One thing is waiting for you: post 1 bill.')
    expect(home.statusSentence(waiting, singular)).toBe('4 steps are waiting for you. The biggest: approve 3 adjustments.')
  })
})

describe('the snapshot', () => {
  it('leans on the pack’s home list, then what you used last', () => {
    const entries = apps.flatMap((app) => app.models.map((model) => ({ app, model })))
    const order = (home_: string | null) => home.rankModels(entries, home_, recents).map((e) => e.model.model)
    expect(order(null)[0]).toBe('contact')
    expect(order('/billing/bill')[0]).toBe('bill')
  })

  it('takes one money total from each list first, names each with its list, and opens that list', async () => {
    serve()
    const snapshot = await home.loadSnapshot(apps, '/billing/bill')
    expect(snapshot.figures.map((f) => [f.summary.label, f.to])).toEqual([
      ['Bills · Outstanding', '/billing/bill?filter=state%3Ain%3Aposted'],
      ['Bills · Overdue', '/billing/bill?filter=payment_status%3Ain%3Aoverdue'],
      ['Contacts · Owed to us', '/core/contact?filter=owed%3Agte%3A0.01'],
    ])
    // A list with nothing in the nav is never asked for figures.
    expect(asked).not.toContain('/data/billing/allocation/aggregate/')
    // Keys can't collide across lists, and a figure with no tile of its own wears its list's icon.
    expect(snapshot.figures[0].summary.key).toBe('billing.bill.outstanding')
    expect(snapshot.figures[0].summary.icon).toBe('receipt')
  })

  it("never lets one list's figures crowd out another's money, and leaves averages off the home", async () => {
    serve()
    responses.set('/data/billing/adjustment/aggregate/', {
      summaries: [
        { key: 'n', label: 'Adjustments', aggregate: 'count', type: 'integer', value: '3', filter: [] },
        { key: 'avg', label: 'Average size', aggregate: 'avg', type: 'currency', value: '900.00', filter: [] },
        { key: 'sum', label: 'Overdue', aggregate: 'sum', type: 'currency', value: '500.00', filter: ['x:in:y'], icon: 'alarm-clock' },
      ],
    })
    const snapshot = await home.loadSnapshot(apps, '/billing/bill')
    const labels = snapshot.figures.map((f) => f.summary.label)
    // A money total from each of the three lists is in before any list gets a second figure.
    expect(labels).toEqual(['Bills · Outstanding', 'Bills · Overdue', 'Contacts · Owed to us', 'Adjustments · Overdue'])
    expect(labels).not.toContain('Adjustments · Average size')
    // The list's own icon, so two lists' "Overdue" never look alike.
    expect(snapshot.figures.find((f) => f.summary.label === 'Adjustments · Overdue')?.summary.icon).toBe('scale')
  })

  it('offers "New …" only where this person may create, home list first', async () => {
    serve()
    const snapshot = await home.loadSnapshot(apps, '/billing/bill')
    expect(snapshot.creates.map((c) => [c.label, c.to])).toEqual([
      ['New bill', '/billing/bill/new'],
      ['New contact', '/core/contact/new'],
    ])
  })

  it('keeps the rest of the page when one part fails', async () => {
    serve()
    responses.delete('/waiting/')
    const snapshot = await home.loadSnapshot(apps, null)
    expect(snapshot.waiting).toBeNull()
    expect(snapshot.recents).toHaveLength(1)
    expect(snapshot.figures.length).toBeGreaterThan(0)
  })
})

describe('the page', () => {
  const user = { display_name: 'Hassan Khan' } as never

  it('draws the work, the names and the figures from a snapshot', async () => {
    const { renderToStaticMarkup } = await import('react-dom/server')
    serve()
    const snapshot = await home.loadSnapshot(apps, '/billing/bill')
    const html = renderToStaticMarkup(
      <home.HomeView user={user} apps={apps} state={{ status: 'ready', snapshot, refreshing: false }} onRetry={() => {}} />,
    )
    expect(html).toMatch(/(Good (morning|afternoon|evening)|Still up), Hassan/)
    expect(html).toContain('4 steps are waiting for you. The biggest: approve 3 adjustments.')
    expect(html).toContain('Approve 3 adjustments')
    expect(html).toContain('ADJ-0009')
    expect(html).toContain('and 2 more')
    expect(html).toContain('Federal Steel')
    expect(html).toContain('New bill')
    expect(html).toContain('Outstanding')
  })

  it('is calm when nothing waits, and sketches every section while loading', async () => {
    const { renderToStaticMarkup } = await import('react-dom/server')
    serve()
    const snapshot = { ...(await home.loadSnapshot(apps, null)), waiting: [] }
    const calm = renderToStaticMarkup(
      <home.HomeView user={user} apps={apps} state={{ status: 'ready', snapshot, refreshing: false }} onRetry={() => {}} />,
    )
    expect(calm).toContain('Nothing needs you right now.')
    expect(calm).toContain('Nothing is waiting for you')
    const loading = renderToStaticMarkup(<home.HomeView user={user} apps={null} state={{ status: 'loading' }} onRetry={() => {}} />)
    expect(loading).toContain('aria-busy="true"')
    expect(loading).toContain('Waiting for you')
    expect(loading).toContain('Pick up where you left off')
  })
})
