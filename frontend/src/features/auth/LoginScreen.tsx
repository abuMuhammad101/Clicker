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
              secondaryBelow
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
const ASIDE_POINTS = ['Track every piece of work', 'Bill it once it’s done', 'Know what you’re owed']

const field = (type: FieldType, label: string, extra: Partial<FieldSchema> = {}): FieldSchema => ({
  type,
  label,
  required: false,
  read_only: true,
  visible_when: null,
  ...extra,
})

/**
 * An invoice list, because every business has one: whoever is about to sign in, and whichever
 * packs their company runs, the preview promises nothing that belongs to one trade.
 */
const PREVIEW_COLUMNS: { name: string; field: FieldSchema; width: number }[] = [
  { name: 'customer', field: field('text', 'Customer'), width: 210 },
  { name: 'number', field: field('text', 'Number', { assigned: 'Assigned on save' }), width: 112 },
  { name: 'about', field: field('text', 'For'), width: 200 },
  {
    name: 'payment_status',
    field: field('selection', 'Payment', {
      choices: [
        { value: 'unpaid', label: 'Unpaid' },
        { value: 'partial', label: 'Part paid' },
        { value: 'overdue', label: 'Overdue' },
        { value: 'paid', label: 'Paid' },
      ],
      tones: { unpaid: 'info', partial: 'warning', overdue: 'danger', paid: 'positive' },
    }),
    width: 120,
  },
  { name: 'due_date', field: field('date', 'Due'), width: 116 },
  { name: 'amount_total', field: field('currency', 'Amount', { currency: 'PKR', decimal_places: 2 }), width: 150 },
  { name: 'balance', field: field('currency', 'Balance', { currency: 'PKR', decimal_places: 2 }), width: 150 },
]

type PreviewRow = Record<string, string | null>

const PREVIEW_ROWS: PreviewRow[] = [
  { customer: 'Indus Textile Mills', number: 'INV-0142', about: 'Loom servicing, March', payment_status: 'unpaid', due_date: '2026-12-21', amount_total: '486500.00', balance: '486500.00' },
  { customer: 'Crescent Public School', number: 'INV-0141', about: 'Term fees, 40 students', payment_status: 'partial', due_date: '2026-12-12', amount_total: '1240000.00', balance: '640000.00' },
  { customer: 'Kohinoor Builders', number: 'INV-0140', about: 'Site survey and drawings', payment_status: 'overdue', due_date: '2026-12-08', amount_total: '935250.00', balance: '935250.00' },
  { customer: 'Lahore Solar Works', number: 'INV-0139', about: 'Panel installation', payment_status: 'unpaid', due_date: '2026-12-29', amount_total: '312000.00', balance: '312000.00' },
  { customer: 'Habib Pharmacy', number: 'INV-0138', about: 'Cold-chain delivery', payment_status: 'paid', due_date: '2026-12-14', amount_total: '158400.00', balance: '0.00' },
  { customer: 'Sialkot Surgical Co.', number: 'INV-0137', about: 'Printed catalogues', payment_status: 'unpaid', due_date: '2027-01-02', amount_total: '84000.00', balance: '84000.00' },
  { customer: 'Faisal Auto Parts', number: 'INV-0136', about: 'Workshop repairs', payment_status: 'paid', due_date: '2026-12-10', amount_total: '421750.00', balance: '0.00' },
  { customer: 'Margalla Fitness', number: 'INV-0135', about: 'Membership, December', payment_status: 'partial', due_date: '2026-12-20', amount_total: '268900.00', balance: '68900.00' },
  { customer: 'Ravi Foods', number: 'INV-0134', about: 'Event catering', payment_status: 'unpaid', due_date: '2026-12-27', amount_total: '96500.00', balance: '96500.00' },
  { customer: 'Mehran Electronics', number: 'INV-0133', about: 'Annual support', payment_status: 'overdue', due_date: '2026-12-09', amount_total: '1785000.00', balance: '1785000.00' },
  { customer: 'Gulshan Housing Society', number: 'INV-0132', about: 'Maintenance charges', payment_status: 'paid', due_date: '2026-12-15', amount_total: '532300.00', balance: '0.00' },
  { customer: 'Quetta Dry Fruits', number: 'INV-0131', about: 'Packaging design', payment_status: 'unpaid', due_date: '2026-12-31', amount_total: '147600.00', balance: '147600.00' },
  { customer: 'Indus Textile Mills', number: 'INV-0130', about: 'Spare parts supply', payment_status: 'paid', due_date: '2026-12-05', amount_total: '389000.00', balance: '0.00' },
  { customer: 'Crescent Public School', number: 'INV-0129', about: 'Uniform order', payment_status: 'unpaid', due_date: '2027-01-04', amount_total: '702500.00', balance: '702500.00' },
  { customer: 'Kohinoor Builders', number: 'INV-0128', about: 'Consulting retainer', payment_status: 'partial', due_date: '2026-12-21', amount_total: '618000.00', balance: '218000.00' },
  { customer: 'Habib Pharmacy', number: 'INV-0127', about: 'Shelving fit-out', payment_status: 'paid', due_date: '2026-12-11', amount_total: '74250.00', balance: '0.00' },
]

function LoginAside() {
  return (
    <aside className="login-aside" aria-hidden="true" inert>
      <div className="login-aside__intro">
        <p className="login-aside__title">Run your business from one place.</p>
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
