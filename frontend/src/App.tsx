import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'
import { useAuth } from './features/auth/authContext'
import { LoginScreen } from './features/auth/LoginScreen'
import { loginUrl, safeNext } from './features/auth/redirects'
import { SessionExpiredDialog } from './features/auth/SessionExpiredDialog'
import './features/auth/auth.css'
import { useLocation } from './lib/router'
import { SetupPage } from './features/setup/SetupPage'
import { fetchWorkspace, WorkspaceContext, type Workspace } from './features/setup/workspace'
import { parsePrintPath } from './records'
import { AppShell } from './shell/AppShell'
import { DocumentPage } from './surfaces/DocumentPage'

/**
 * The auth gate. Every route except /login requires a session; an
 * anonymous visitor is sent to /login?next=<where they were going> and
 * returned there after signing in. Everything signed-in lives inside
 * AppShell, which owns the routes. A session that ends mid-page doesn't
 * navigate anywhere: the shell stays mounted and SessionExpiredDialog asks
 * for the password on top.
 */
function App() {
  const { state, retry } = useAuth()
  const { pathname, search } = useLocation()

  if (state.status === 'checking') return <div className="boot-screen" aria-busy="true" />
  if (state.status === 'unreachable') {
    return (
      <div className="boot-screen boot-screen--error" role="alert">
        <h1 className="boot-screen__title">Clicker can’t reach its server</h1>
        <p className="boot-screen__message">{state.message}</p>
        <Button variant="outline" onClick={retry} className="h-[var(--control-height)]">
          Try again
        </Button>
      </div>
    )
  }

  // Password links work signed in or not: the link names whose password it is.
  if (pathname === '/set-password') return <LoginScreen mode="set" />
  if (pathname === '/forgot-password' && state.status !== 'authenticated') return <LoginScreen mode="forgot" />

  if (pathname === '/login') {
    if (state.status === 'authenticated') {
      return <Redirect to={safeNext(new URLSearchParams(search).get('next'))} />
    }
    return <LoginScreen />
  }

  if (state.status === 'anonymous') return <Redirect to={loginUrl(pathname + search)} />

  const printing = parsePrintPath(pathname)
  return (
    <SetupGate>
      {printing ? <DocumentPage key={pathname} target={printing} /> : <AppShell user={state.user} />}
      {state.expired && <SessionExpiredDialog user={state.user} />}
    </SetupGate>
  )
}

/**
 * A company that hasn't chosen its pack yet shows the setup page to someone
 * who may choose it; everyone else (and a company already set up) goes straight
 * to the app. Choosing reloads, so the registry, roles and routes are the new pack's.
 */
function SetupGate({ children }: { children: React.ReactNode }) {
  const [workspace, setWorkspace] = useState<Workspace | null | 'failed'>(null)

  useEffect(() => {
    let cancelled = false
    fetchWorkspace()
      .then((next) => !cancelled && setWorkspace(next))
      // An older server without setup: carry on into the app as before.
      .catch(() => !cancelled && setWorkspace('failed'))
    return () => {
      cancelled = true
    }
  }, [])

  if (workspace === null) return <div className="boot-screen" aria-busy="true" />
  if (workspace !== 'failed' && workspace.needs_setup && workspace.can_set_up) {
    return <SetupPage workspace={workspace} onDone={(next) => window.location.replace(next.home ?? '/')} />
  }
  return <WorkspaceContext.Provider value={workspace === 'failed' ? null : workspace}>{children}</WorkspaceContext.Provider>
}

function Redirect({ to }: { to: string }) {
  useEffect(() => {
    window.location.replace(to)
  }, [to])
  return <div className="boot-screen" />
}

export default App
