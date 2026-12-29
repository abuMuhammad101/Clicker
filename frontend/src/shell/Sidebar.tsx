import { ChevronDown, ChevronRight, Clock, PanelLeftClose, PanelLeftOpen, Search, SquareTerminal } from 'lucide-react'
import { COMMAND_SHORTCUT, openCommandBar } from './commandBar'
import { Skeleton } from '@/components/ui/skeleton'
import { BrandMark } from '@/components/BrandMark'
import { Tooltip, TooltipProvider } from '@/components/ui/tooltip'
import { Link } from '@/lib/Link'
import { useHoverIntent } from './useHoverIntent'
import { cn } from '@/lib/utils'
import { viewingAs } from '@/lib/viewAs'
import { ModelIcon } from './ModelIcon'
import type { RegistryApp } from './useRegistry'

interface SidebarProps {
  registry: { status: 'loading' } | { status: 'error'; message: string } | { status: 'ready'; apps: RegistryApp[] }
  onRetry: () => void
  pathname: string
  /** The narrow icon rail, as opposed to the full-width sidebar. */
  collapsed: boolean
  onToggle: () => void
  /** App labels whose section is folded shut. Per user, kept on the server. */
  foldedSections: string[]
  onToggleSection: (appLabel: string) => void
  /** On a phone the sidebar is a drawer over the page: whether it is open. Null where it has a place of its own. */
  drawer?: 'open' | 'closed' | null
}

/**
 * Navigation, generated. Every group, link and icon comes from the registry
 * endpoint; nothing here names a module or a model. Installing a module adds
 * its models to this list with no change to this file. The fixed entries are
 * Search, Recent and Command, because none of them is a module.
 *
 * Collapsed, the sidebar is an icon rail, not nothing: you can still see
 * where you are and where you can go. The rail shows every model's icon
 * whatever the sections' fold state, since folding is about reading a long
 * list, which a rail never is.
 */
export function Sidebar({
  registry,
  onRetry,
  pathname,
  collapsed: collapsedChoice,
  onToggle,
  foldedSections,
  onToggleSection,
  drawer = null,
}: SidebarProps) {
  // The rail floats open over the page when the pointer rests on it (or focus
  // moves into it); the persisted choice (`collapsedChoice`) never changes.
  const { open: floating, handlers } = useHoverIntent(collapsedChoice && !drawer)
  const collapsed = collapsedChoice && !floating && !drawer
  return (
    <TooltipProvider>
    <div
      className={cn(
        'sidebar-slot',
        drawer ? `sidebar-slot--drawer sidebar-slot--${drawer}` : collapsedChoice && 'sidebar-slot--collapsed',
      )}
    >
    {drawer === 'open' && <button type="button" className="sidebar-scrim" aria-label="Close menu" onClick={onToggle} />}
    <nav
      className={cn('sidebar', collapsed && 'sidebar--collapsed', floating && 'sidebar--floating')}
      aria-label="Modules"
      {...handlers}
    >
      <div className="sidebar__head">
        {!collapsed && (
          <Link to="/" className="sidebar__brand">
            <BrandMark />
            Clicker
          </Link>
        )}
        <button
          type="button"
          className="sidebar__toggle"
          onClick={onToggle}
          aria-label={drawer ? 'Close menu' : collapsedChoice ? 'Pin sidebar open' : 'Collapse sidebar'}
          aria-expanded={drawer ? drawer === 'open' : !collapsedChoice}
        >
          {collapsedChoice && !drawer ? <PanelLeftOpen className="size-4" /> : <PanelLeftClose className="size-4" />}
        </button>
      </div>

      <div className="sidebar__body">
        <ul className="sidebar__list">
          <li>
            {collapsed ? (
              <Tooltip label={`Search (${COMMAND_SHORTCUT})`}>
                <button type="button" className="sidebar__link" onClick={openCommandBar} aria-label="Search">
                  <Search className="sidebar__icon" aria-hidden />
                </button>
              </Tooltip>
            ) : (
              <button type="button" className="sidebar__link" onClick={openCommandBar}>
                <Search className="sidebar__icon" aria-hidden />
                <span className="sidebar__label">Search</span>
                <kbd className="sidebar__search-key">{COMMAND_SHORTCUT}</kbd>
              </button>
            )}
          </li>
          <li>
            <NavLink to="/" label="Recent" active={pathname === '/'} collapsed={collapsed}>
              <Clock className="sidebar__icon" aria-hidden />
            </NavLink>
          </li>
          {!viewingAs() && (
            <li>
              <NavLink to="/command" label="Command" active={pathname === '/command' || pathname.startsWith('/command/')} collapsed={collapsed}>
                <SquareTerminal className="sidebar__icon" aria-hidden />
              </NavLink>
            </li>
          )}
        </ul>

        {registry.status === 'loading' && (
          <div className="sidebar__group" aria-busy="true">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="sidebar__skeleton" />
            ))}
          </div>
        )}

        {registry.status === 'error' && !collapsed && (
          <div className="sidebar__error" role="alert">
            <p>Navigation didn’t load.</p>
            <button type="button" onClick={onRetry} className="sidebar__retry">
              Try again
            </button>
          </div>
        )}

        {registry.status === 'ready' &&
          registry.apps.map((app) => {
            const folded = !collapsed && foldedSections.includes(app.app_label)
            const listId = `sidebar-section-${app.app_label}`
            return (
              <section key={app.app_label} className="sidebar__group" aria-label={app.label}>
                {collapsed ? (
                  <hr className="sidebar__divider" />
                ) : (
                  <button
                    type="button"
                    className="sidebar__group-toggle"
                    aria-expanded={!folded}
                    aria-controls={listId}
                    onClick={() => onToggleSection(app.app_label)}
                  >
                    {folded ? (
                      <ChevronRight className="sidebar__chevron" aria-hidden />
                    ) : (
                      <ChevronDown className="sidebar__chevron" aria-hidden />
                    )}
                    <span className="sidebar__group-label">{app.label}</span>
                  </button>
                )}
                {!folded && (
                  <ul className="sidebar__list" id={listId}>
                    {app.models.filter((entry) => entry.nav !== false).map((entry) => {
                      const active = pathname === entry.route || pathname.startsWith(`${entry.route}/`)
                      return (
                        <li key={entry.route}>
                          <NavLink
                            to={entry.route}
                            label={entry.label}
                            title={
                              collapsed && app.label.toLowerCase() !== entry.label.toLowerCase()
                                ? `${entry.label} · ${app.label}`
                                : entry.label
                            }
                            active={active}
                            collapsed={collapsed}
                          >
                            <ModelIcon name={entry.icon} className="sidebar__icon" />
                          </NavLink>
                        </li>
                      )
                    })}
                  </ul>
                )}
              </section>
            )
          })}
      </div>
    </nav>
    </div>
    </TooltipProvider>
  )
}

function NavLink({
  to,
  label,
  title,
  active,
  collapsed,
  children,
}: {
  to: string
  label: string
  title?: string
  active: boolean
  collapsed: boolean
  children: React.ReactNode
}) {
  const link = (
    <Link
      to={to}
      className={cn('sidebar__link', active && 'sidebar__link--active')}
      aria-current={active ? 'page' : undefined}
      aria-label={collapsed ? label : undefined}
    >
      {children}
      {!collapsed && <span className="sidebar__label">{label}</span>}
    </Link>
  )
  // On the rail there is no label, so the tooltip supplies it (and the module).
  return collapsed ? <Tooltip label={title ?? label}>{link}</Tooltip> : link
}
