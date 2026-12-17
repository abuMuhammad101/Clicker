import { Calendar, Check, CornerDownRight, Percent } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { BrandMark } from '@/components/BrandMark'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { apiGet, apiUrl } from '@/lib/api'
import { useAuth } from './authContext'
import { safeNext } from './redirects'
import { SignInForm } from './SignInForm'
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
export function LoginScreen() {
  const { login } = useAuth()
  const next = safeNext(new URLSearchParams(window.location.search).get('next'))
  const [state, setState] = useState<ProvidersState>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    document.title = 'Sign in · Clicker'
  }, [])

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
          <h1 className="login-card__title">Sign in to Clicker</h1>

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

          <p className="login-foot">Accounts are created by your administrator.</p>
        </div>
      </section>
      <LoginAside />
    </main>
  )
}

/**
 * The right half: a headline, three things the product does, and a list the way the app draws one,
 * bleeding off the panel's edges. Decoration only: invented rows, nothing fetched, nothing that
 * could differ by who is about to sign in.
 */
const ASIDE_POINTS = ['Track every job', 'Invoice on approval', 'Know what you’re owed']

interface PreviewRow {
  created: string
  job: string
  tag?: string
  docs: number
  collected: number
  onTime: number
}

const PREVIEW_ROWS: PreviewRow[] = [
  { created: 'Dec 16 2:34 PM', job: 'Clear 2 × 40ft containers, Karachi port', docs: 94, collected: 91, onTime: 96 },
  { created: 'Dec 16 2:31 PM', job: 'Import permit renewal, textile machinery', docs: 91, collected: 88, onTime: 92 },
  { created: 'Dec 16 2:28 PM', job: 'Air freight clearance, pharma samples', tag: 'Rush', docs: 88, collected: 86, onTime: 89 },
  { created: 'Dec 16 2:25 PM', job: 'Re-export bond, auto parts', docs: 96, collected: 93, onTime: 94 },
  { created: 'Dec 16 2:22 PM', job: 'Bulk cargo survey, edible oil', tag: 'New customer', docs: 89, collected: 87, onTime: 88 },
  { created: 'Dec 16 2:19 PM', job: 'Duty assessment appeal, solar panels', tag: 'Duty dispute', docs: 92, collected: 84, onTime: 45 },
  { created: 'Dec 16 2:16 PM', job: 'Port Qasim clearance, steel coils', tag: 'Repeat customer', docs: 97, collected: 92, onTime: 91 },
  { created: 'Dec 16 2:08 PM', job: 'Detention claim, 3 reefers', tag: 'At risk', docs: 78, collected: 55, onTime: 32 },
  { created: 'Dec 16 2:01 PM', job: 'Sea freight clearance, cotton yarn', docs: 95, collected: 90, onTime: 97 },
  { created: 'Dec 16 1:58 PM', job: 'Warehouse release, electronics', docs: 93, collected: 89, onTime: 84 },
  { created: 'Dec 16 1:55 PM', job: 'Transit clearance to Kabul, tyres', docs: 91, collected: 87, onTime: 81 },
  { created: 'Dec 16 1:49 PM', job: 'Export documentation, surgical goods', docs: 96, collected: 94, onTime: 93 },
  { created: 'Dec 16 1:42 PM', job: 'Clear 1 × 20ft container, rice', docs: 90, collected: 91, onTime: 90 },
  { created: 'Dec 16 1:37 PM', job: 'Import clearance, packaging film', docs: 92, collected: 86, onTime: 88 },
  { created: 'Dec 16 1:30 PM', job: 'Sea freight clearance, citrus', docs: 95, collected: 90, onTime: 94 },
]

/** Below this a score reads as trouble: the cell turns danger-tinted instead of positive. */
const PREVIEW_LOW = 60

function LoginAside() {
  return (
    <aside className="login-aside" aria-hidden="true">
      <div className="login-aside__intro">
        <p className="login-aside__title">Run every job from one record.</p>
        <ul className="login-aside__points">
          {ASIDE_POINTS.map((point) => (
            <li key={point}>{point}</li>
          ))}
        </ul>
      </div>
      <div className="login-preview">
        <table className="login-preview__table">
          <thead>
            <tr>
              <th className="login-preview__index" />
              <th className="login-preview__created">
                <span><Calendar aria-hidden />Created</span>
              </th>
              <th className="login-preview__job">
                <span><CornerDownRight aria-hidden />Job</span>
              </th>
              <th className="login-preview__score">
                <span><Percent aria-hidden />Docs ready</span>
              </th>
              <th className="login-preview__score">
                <span><Percent aria-hidden />Collected</span>
              </th>
              <th className="login-preview__score">
                <span><Percent aria-hidden />On time</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {PREVIEW_ROWS.map((row, index) => (
              <tr key={row.created}>
                <td className="login-preview__index">{index + 1}</td>
                <td className="login-preview__created">{row.created}</td>
                <td className="login-preview__job">
                  <div className="login-preview__job-cell">
                    <span className="login-preview__job-text">{row.job}</span>
                    {row.tag && <span className="login-preview__tag">{row.tag}</span>}
                  </div>
                </td>
                <PreviewScore value={row.docs} low={row.docs < PREVIEW_LOW} />
                <PreviewScore value={row.collected} low={row.collected < PREVIEW_LOW} />
                <PreviewScore value={row.onTime} low={row.onTime < PREVIEW_LOW} />
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </aside>
  )
}

function PreviewScore({ value, low }: { value: number; low: boolean }) {
  return (
    <td className={low ? 'login-preview__score login-preview__score--low' : 'login-preview__score'}>
      <span className="login-preview__value">{value}%</span>
      {!low && <Check className="login-preview__check" aria-hidden />}
      <span className="login-preview__bar" style={{ width: `${Math.max(value * 0.7, 4)}%` }} />
    </td>
  )
}
