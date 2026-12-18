import { useCallback, useEffect, useState } from 'react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { isNumericType, renderListCell } from '@/fields/listRegistry'
import { ListCell } from '@/fields/shared/ListCell'
import { typeIcon } from '@/fields/typeIcons'
import { cn } from '@/lib/utils'
import type { FieldSchema, FieldType } from '@/types/schema'
import '@/features/list-renderer/ListRenderer.css'
import { apiGet, apiUrl } from '@/lib/api'
import { useAuth } from './authContext'
import { safeNext } from './redirects'
import { ForgotForm, SetPasswordForm } from './PasswordForms'
import { SignInForm } from './SignInForm'
import { Link } from '@/lib/Link'
import './auth.css'

/** One way to sign in, as GET /api/auth/providers/ lists it. */
interface Provider {
  id: string
  label: string
}

type ProvidersState =
  | { status: 'loading' }
  | { status: 'error' }
  | { status: 'ready'; providers: Provider[] }

/**
 * The sign-in screen, drawn from the providers the backend offers. Today that
 * is only "password"; a single sign-on provider added on the backend shows up
 * here as a button with no change to this screen.
 */
export function LoginScreen({ mode = 'sign-in' }: { mode?: 'sign-in' | 'forgot' | 'set' }) {
  const { login } = useAuth()
  const next = safeNext(new URLSearchParams(window.location.search).get('next'))
  const [state, setState] = useState<ProvidersState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  const [title, setTitle] = useState(mode === 'forgot' ? 'Forgot your password?' : mode === 'set' ? 'Set your password' : 'Sign in to Clicker')
  useEffect(() => {
    document.title = `${mode === 'sign-in' ? 'Sign in' : 'Password'} · Clicker`
  }, [mode])

  useEffect(() => {
    let cancelled = false
    apiGet<{ providers: Provider[] }>('/auth/providers/', { probe: true })
      .then(({ providers }) => !cancelled && setState({ status: 'ready', providers }))
      .catch(() => !cancelled && setState({ status: 'error' }))
    return () => {
      cancelled = true
    }
  }, [attempt])

  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((n) => n + 1)
  }, [])

  const password = state.status === 'ready' && state.providers.some((p) => p.id === 'password')
  const others = state.status === 'ready' ? state.providers.filter((p) => p.id !== 'password') : []

  return (
    <main className="login-page">
      <section className="login-main">
        <div className="login-brand">
          <BrandMark size={28} />
          <span className="login-brand__name">Clicker</span>
        </div>
        <div className="login-card">
          <h1 className="login-card__title">{title}</h1>
          {mode === 'forgot' && <ForgotForm />}
          {mode === 'set' && <SetPasswordForm onTitle={setTitle} />}
          {mode === 'sign-in' && (
          <>

          {state.status === 'loading' && (
            <div className="login-card__loading" aria-busy="true">
              <Skeleton className="h-[var(--control-height-xl)] w-full" />
              <Skeleton className="h-[var(--control-height-xl)] w-full" />
            </div>
          )}

          {state.status === 'error' && (
            <div className="login-card__error" role="alert">
              <p>Can’t reach the server. Check your connection and try again.</p>
              <Button variant="outline" onClick={retry} className="h-[var(--control-height)]">
                Try again
              </Button>
            </div>
          )}

          {password && (
            <SignInForm
              secondaryAction={
                <Link to="/forgot-password" className="login-card__link">
                  Forgot password?
                </Link>
              }
              submitLabel="Continue"
              onSubmit={async (username, password) => {
                await login(username, password)
                // Back to wherever the user was headed before being sent here.
                window.location.replace(next)
              }}
            />
          )}

          {/* Other ways in (single sign-on) sit under the password form, behind an "or" rule. None
              are configured today, so neither the rule nor a button draws. */}
          {others.length > 0 && (
            <div className="login-card__providers">
              {password && (
                <p className="login-card__or">
                  <span>or</span>
                </p>
              )}
              {others.map((provider) => (
                <Button key={provider.id} asChild variant="outline" className="login-card__provider w-full">
                  <a href={apiUrl(`/auth/${encodeURIComponent(provider.id)}/start/?next=${encodeURIComponent(next)}`)}>
                    Continue with {provider.label}
                  </a>
                </Button>
              ))}
            </div>
          )}

          <p className="login-foot">New here? Ask whoever runs your team in Clicker to invite you.</p>
          </>
          )}
        </div>
      </section>
      <LoginAside />
    </main>
  )
}

/**
 * The right half: a headline, three things the product does, and the app's own list, bleeding off
 * the panel's edges. It is the real list's markup, header and cell components (the same chips,
 * identifiers, dates and amounts a signed-in user sees), fed invented rows: nothing is fetched,
 * because nobody is signed in yet, and nothing could differ by who is about to sign in.
 */
const ASIDE_POINTS = ['Track every job', 'Invoice on approval', 'Know what you’re owed']

const field = (type: FieldType, label: string, extra: Partial<FieldSchema> = {}): FieldSchema => ({
  type,
  label,
  required: false,
  read_only: true,
  visible_when: null,
  ...extra,
})

/** The clearing agency's Jobs list, as its schema declares it (clearance.Job, list_display). */
const PREVIEW_COLUMNS: { name: string; field: FieldSchema; width: number }[] = [
  { name: 'client', field: field('text', 'Client'), width: 210 },
  { name: 'number', field: field('text', 'Number', { assigned: 'Assigned on save' }), width: 112 },
  { name: 'goods', field: field('text', 'Goods'), width: 190 },
  {
    name: 'state',
    field: field('selection', 'State', {
      choices: [
        { value: 'documents_in', label: 'Documents in' },
        { value: 'gd_filed', label: 'GD filed' },
        { value: 'assessed', label: 'Assessed' },
        { value: 'duty_paid', label: 'Duty paid' },
        { value: 'examined', label: 'Examined' },
        { value: 'released', label: 'Released' },
        { value: 'gate_out', label: 'Gate-out' },
      ],
      tones: {
        documents_in: 'info', gd_filed: 'info', assessed: 'warning', duty_paid: 'warning',
        examined: 'warning', released: 'positive', gate_out: 'positive',
      },
    }),
    width: 136,
  },
  {
    name: 'demurrage_status',
    field: field('selection', 'Demurrage', {
      choices: [
        { value: 'cleared', label: 'Cleared' },
        { value: 'comfortable', label: '5+ days' },
        { value: 'soon', label: '3–5 days' },
        { value: 'urgent', label: '0–2 days' },
        { value: 'accruing', label: 'Accruing' },
      ],
      tones: { cleared: 'positive', comfortable: 'neutral', soon: 'warning', urgent: 'danger', accruing: 'critical' },
    }),
    width: 120,
  },
  { name: 'demurrage_next_deadline', field: field('date', 'Deadline'), width: 116 },
  { name: 'billable_total', field: field('currency', 'To be invoiced', { currency: 'PKR', decimal_places: 2 }), width: 150 },
]

type PreviewRow = Record<string, string | null>

const PREVIEW_ROWS: PreviewRow[] = [
  { client: 'Indus Textile Mills', number: 'JOB-0142', goods: 'Ring spinning frames', state: 'assessed', demurrage_status: 'soon', demurrage_next_deadline: '2026-12-21', billable_total: '486500.00' },
  { client: 'Crescent Agro Foods', number: 'JOB-0141', goods: 'Palm olein, bulk', state: 'duty_paid', demurrage_status: 'urgent', demurrage_next_deadline: '2026-12-18', billable_total: '1240000.00' },
  { client: 'Kohinoor Steel', number: 'JOB-0140', goods: 'Hot-rolled coils', state: 'examined', demurrage_status: 'accruing', demurrage_next_deadline: '2026-12-14', billable_total: '935250.00' },
  { client: 'Lahore Solar Works', number: 'JOB-0139', goods: 'Mono PERC panels', state: 'gd_filed', demurrage_status: 'comfortable', demurrage_next_deadline: '2026-12-29', billable_total: '312000.00' },
  { client: 'Habib Pharma', number: 'JOB-0138', goods: 'API samples, air', state: 'released', demurrage_status: 'cleared', demurrage_next_deadline: null, billable_total: '158400.00' },
  { client: 'Sialkot Surgical Co.', number: 'JOB-0137', goods: 'Stainless instruments', state: 'documents_in', demurrage_status: 'comfortable', demurrage_next_deadline: '2027-01-02', billable_total: '84000.00' },
  { client: 'Faisal Auto Parts', number: 'JOB-0136', goods: 'Brake assemblies', state: 'gate_out', demurrage_status: 'cleared', demurrage_next_deadline: null, billable_total: '421750.00' },
  { client: 'Karachi Packaging', number: 'JOB-0135', goods: 'BOPP film rolls', state: 'assessed', demurrage_status: 'soon', demurrage_next_deadline: '2026-12-20', billable_total: '268900.00' },
  { client: 'Punjab Rice Exports', number: 'JOB-0134', goods: 'Jute bags, empty', state: 'duty_paid', demurrage_status: 'comfortable', demurrage_next_deadline: '2026-12-27', billable_total: '96500.00' },
  { client: 'Mehran Electronics', number: 'JOB-0133', goods: 'LED panels, 2 × 40ft', state: 'examined', demurrage_status: 'urgent', demurrage_next_deadline: '2026-12-18', billable_total: '1785000.00' },
  { client: 'Gulf Tyre Traders', number: 'JOB-0132', goods: 'Truck tyres, transit', state: 'released', demurrage_status: 'cleared', demurrage_next_deadline: null, billable_total: '532300.00' },
  { client: 'Quetta Dry Fruits', number: 'JOB-0131', goods: 'Cold-store racking', state: 'gd_filed', demurrage_status: 'comfortable', demurrage_next_deadline: '2026-12-31', billable_total: '147600.00' },
  { client: 'Indus Textile Mills', number: 'JOB-0130', goods: 'Dye chemicals', state: 'gate_out', demurrage_status: 'cleared', demurrage_next_deadline: null, billable_total: '389000.00' },
  { client: 'Crescent Agro Foods', number: 'JOB-0129', goods: 'Canola seed, bulk', state: 'documents_in', demurrage_status: 'comfortable', demurrage_next_deadline: '2027-01-04', billable_total: '702500.00' },
  { client: 'Kohinoor Steel', number: 'JOB-0128', goods: 'Galvanised sheet', state: 'assessed', demurrage_status: 'soon', demurrage_next_deadline: '2026-12-21', billable_total: '618000.00' },
  { client: 'Habib Pharma', number: 'JOB-0127', goods: 'Blister foil', state: 'released', demurrage_status: 'cleared', demurrage_next_deadline: null, billable_total: '74250.00' },
]

function LoginAside() {
  return (
    <aside className="login-aside" aria-hidden="true" inert>
      <div className="login-aside__intro">
        <p className="login-aside__title">Run every job from one record.</p>
        <ul className="login-aside__points">
          {ASIDE_POINTS.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      </div>
      <div className="login-preview">
        <div className="list-table" role="table">
          <div className="list-header" role="row">
            {PREVIEW_COLUMNS.map((column) => {
              const Icon = typeIcon(column.field.type)
              return (
                <div
                  key={column.name}
                  role="columnheader"
                  className={cn('list-header__cell', isNumericType(column.field.type) && 'list-header__cell--numeric')}
                  style={{ width: column.width }}
                >
                  <span className="list-header__sort">
                    <Icon className="list-header__icon" aria-hidden />
                    <span className="list-header__label">{column.field.label}</span>
                  </span>
                </div>
              )
            })}
          </div>
          {PREVIEW_ROWS.map((row) => (
            <div key={row.number} role="row" className="list-row list-row--static">
              {PREVIEW_COLUMNS.map((column) => (
                <div
                  key={column.name}
                  role="cell"
                  className={cn('list-row__cell', isNumericType(column.field.type) && 'list-row__cell--numeric')}
                  style={{ width: column.width }}
                >
                  <div className="list-row__value">
                    {column.field.assigned ? (
                      <ListCell className="list-cell--identifier">{row[column.name]}</ListCell>
                    ) : (
                      renderListCell({ schema: column.field, value: row[column.name], label: null })
                    )}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>
    </aside>
  )
}
