import { useState } from 'react'
import { ChevronDown, ChevronRight, ChevronUp, Eye, LogOut, ShieldCheck, Menu, SquareTerminal } from 'lucide-react'
import { SaveBar } from '@/components/SaveBar'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useAuth, type User } from '@/features/auth/authContext'
import type { FormState } from '@/features/form-renderer/FormRenderer'
import { parseCommandPath } from '@/features/command/CommandPage'
import { session, setPanelOpen, useSession } from '@/features/command/session'
import { TwoStepDialog } from '@/features/auth/TwoStepDialog'
import { ViewAsDialog } from '@/features/view-as/ViewAsDialog'
import { Link } from '@/lib/Link'
import { useLocation } from '@/lib/router'
import { viewingAs } from '@/lib/viewAs'
import { cn } from '@/lib/utils'

export interface Crumb {
  label: string
  /** Omitted for the current page, and for levels with no page of their own. */
  to?: string
}

/** Previous / next record in the list the page was reached from. Page chrome: the form never sees it. */
export interface Stepper {
  position: number
  total: number
  onPrevious?: () => void
  onNext?: () => void
}

interface TopBarProps {
  crumbs: Crumb[]
  stepper?: Stepper | null
  user: User
  /** The page's form, while it has unsaved changes: the bar becomes a save bar. */
  unsaved?: FormState | null
  /** On a phone, where the sidebar is a drawer: opens it. */
  onMenu?: () => void
}

/**
 * Where you are (left), who you are (right), and nothing in the middle: that
 * space is reserved, not filled. While the page's form is dirty, the whole bar
 * transforms into the save bar and returns to this when the form is clean.
 */
export function TopBar({ crumbs, stepper, user, unsaved, onMenu }: TopBarProps) {
  if (unsaved) {
    return (
      <header className={cn('top-bar', 'header--unsaved')}>
        <SaveBar state={unsaved} />
      </header>
    )
  }

  return (
    <header className="top-bar">
      <div className="top-bar__lead">
      {onMenu && (
        <button type="button" className="top-bar__menu" aria-label="Open menu" onClick={onMenu}>
          <Menu aria-hidden />
        </button>
      )}
      {stepper && (
        <div className="record-stepper" role="group" aria-label={`Record ${stepper.position} of ${stepper.total}`} title={`${stepper.position} of ${stepper.total}`}>
          <button
            type="button"
            className="record-stepper__button"
            aria-label="Previous record"
            title="Previous record"
            disabled={!stepper.onPrevious}
            onClick={stepper.onPrevious}
          >
            <ChevronUp aria-hidden />
          </button>
          <button
            type="button"
            className="record-stepper__button"
            aria-label="Next record"
            title="Next record"
            disabled={!stepper.onNext}
            onClick={stepper.onNext}
          >
            <ChevronDown aria-hidden />
          </button>
        </div>
      )}
      <nav className="breadcrumbs" aria-label="Breadcrumb">
        <ol>
          {crumbs.map((crumb, index) => {
            const last = index === crumbs.length - 1
            return (
              <li key={`${index}-${crumb.label}`} className="breadcrumbs__item">
                {index > 0 && <ChevronRight className="breadcrumbs__separator" aria-hidden />}
                {crumb.to && !last ? (
                  <Link to={crumb.to} className="breadcrumbs__link" title={crumb.label}>
                    {crumb.label}
                  </Link>
                ) : (
                  <span
                    className={last ? 'breadcrumbs__current' : 'breadcrumbs__text'}
                    aria-current={last ? 'page' : undefined}
                    title={crumb.label}
                  >
                    {crumb.label}
                  </span>
                )}
              </li>
            )
          })}
        </ol>
      </nav>
      </div>
      <div className="top-bar__tail">
        <CommandButton />
        <UserMenu user={user} />
      </div>
    </header>
  )
}

/** Command beside the page that is open. On Command's own page, or while viewing as a role, there is nothing to open. */
function CommandButton() {
  const { panelOpen } = useSession()
  const { pathname } = useLocation()
  if (viewingAs() || parseCommandPath(pathname) !== undefined) return null
  return (
    <button
      type="button"
      className="top-bar__command"
      aria-label="Ask Clicker"
      aria-pressed={panelOpen}
      title={`Ask Clicker (${/Mac|iPhone|iPad/.test(navigator.platform) ? '⌘J' : 'Ctrl J'})`}
      onClick={() => setPanelOpen(!session().panelOpen)}
    >
      <SquareTerminal aria-hidden />
      <span>Ask Clicker</span>
    </button>
  )
}

function UserMenu({ user }: { user: User }) {
  const { logout } = useAuth()
  const [open, setOpen] = useState(false)
  const [viewAs, setViewAs] = useState(false)
  const [twoStep, setTwoStep] = useState(false)

  return (
    <>
    <ViewAsDialog open={viewAs} onOpenChange={setViewAs} />
    <TwoStepDialog open={twoStep} onOpenChange={setTwoStep} />
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" className="user-menu__trigger" aria-label="Account menu">
          <span className="user-menu__avatar" aria-hidden="true">
            {user.display_name.trim().charAt(0).toUpperCase()}
          </span>
          <span className="user-menu__name">{user.display_name}</span>
          <ChevronDown className="user-menu__chevron" aria-hidden />
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="user-menu">
        <div className="user-menu__who">
          <p className="user-menu__who-name">{user.display_name}</p>
          {(user.email || user.username) && (
            <p className="user-menu__who-detail">{user.email || user.username}</p>
          )}
        </div>
        {user.can_view_as_role && !viewingAs() && (
          <button
            type="button"
            className="user-menu__item"
            onClick={() => {
              setOpen(false)
              setViewAs(true)
            }}
          >
            <Eye className="size-4" aria-hidden />
            View as role…
          </button>
        )}
        {!viewingAs() && (
          <button
            type="button"
            className="user-menu__item"
            onClick={() => {
              setOpen(false)
              setTwoStep(true)
            }}
          >
            <ShieldCheck className="size-4" aria-hidden />
            Two-step sign-in…
          </button>
        )}
        <button type="button" className="user-menu__item" onClick={() => void logout('/login')}>
          <LogOut className="size-4" aria-hidden />
          Sign out
        </button>
      </PopoverContent>
    </Popover>
    </>
  )
}
