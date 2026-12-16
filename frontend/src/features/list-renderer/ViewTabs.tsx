import { useRef, useState, type ReactNode } from 'react'
import { ChevronDown, Layers, LayoutList, Plus, User, Users } from 'lucide-react'
import type { SavedView } from '@/lib/listQuery'
import { cn } from '@/lib/utils'
import { SaveViewDialog, ViewMenu } from './ViewMenu'
import './ViewTabs.css'

/** Views that get a tab of their own; the rest are a "More views" away. */
const MAX_TABS = 5

/**
 * The list's views as tabs under its title: "All <plural>", the module's own views, then the person's own.
 * Shared views, and whatever doesn't fit, are in "More views" (the full menu, with its three sections and
 * delete). "Add view" saves what is on screen under a name. The active tab carries a dot while the list has
 * moved away from it. `trailing` sits at the right end (the archived switch).
 */
export function ViewTabs({
  plural,
  views,
  activeId,
  changed,
  count,
  onApply,
  onSave,
  onUpdate,
  onDelete,
  trailing,
  archived,
}: {
  plural: string
  views: SavedView[] | null
  activeId: string | null
  changed: boolean
  /** The active tab's count, when known. Other views' counts would each be a query; they are not shown. */
  count: number | null
  onApply: (view: SavedView | null) => void
  onSave: (label: string, shared: boolean) => Promise<void>
  onUpdate: () => Promise<void>
  onDelete: (view: SavedView) => Promise<void>
  trailing?: ReactNode
  /** The archived side of the list is showing: no view tab is current. */
  archived: boolean
}) {
  const [saving, setSaving] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)

  const ordered = [
    ...(views ?? []).filter((v) => v.kind === 'module'),
    ...(views ?? []).filter((v) => v.kind === 'personal'),
  ]
  const tabs = ordered.slice(0, MAX_TABS)
  // A view opened from "More views" shows as a tab while it is the one on screen.
  const active = views?.find((v) => v.id === activeId) ?? null
  if (active && !tabs.includes(active)) tabs.push(active)
  const moreCount = (views?.length ?? 0) - tabs.length

  const tab = (key: string, label: string, Icon: typeof Layers, view: SavedView | null) => {
    const on = !archived && (view ? view.id === activeId : activeId === null)
    return (
      <button
        key={key}
        type="button"
        role="tab"
        aria-selected={on}
        tabIndex={on || (archived && key === 'all') ? 0 : -1}
        className={cn('view-tabs__tab', on && 'view-tabs__tab--on')}
        onClick={() => onApply(view)}
        title={view?.owner ? `${label} · ${view.owner}` : label}
      >
        <Icon className="view-tabs__icon" aria-hidden />
        <span className="view-tabs__label">{label}</span>
        {on && count !== null && <span className="view-tabs__count">{count.toLocaleString()}</span>}
        {on && changed && (
          <span className="view-tabs__edited" role="img" aria-label="Edited" title="Changed since this view was opened" />
        )}
      </button>
    )
  }

  // Arrow keys move between tabs, as in any tab strip.
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
    const items = Array.from(listRef.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]') ?? [])
    const index = items.indexOf(document.activeElement as HTMLButtonElement)
    if (index < 0) return
    event.preventDefault()
    const next =
      event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : -1) + items.length) % items.length
    items[next]?.focus()
  }

  return (
    <div className="view-tabs">
      <div className="view-tabs__list" role="tablist" aria-label="Views" ref={listRef} onKeyDown={onKeyDown}>
        {tab('all', `All ${plural}`, LayoutList, null)}
        {tabs.map((view) => tab(view.id, view.label, view.kind === 'module' ? Layers : view.kind === 'personal' ? User : Users, view))}
      </div>
      {views !== null && views.length > 0 && (
        <ViewMenu
          plural={plural}
          views={views}
          activeId={activeId}
          changed={changed}
          onApply={onApply}
          onSave={onSave}
          onUpdate={onUpdate}
          onDelete={onDelete}
          showActions={false}
          trigger={
            <button type="button" className="view-tabs__tab view-tabs__more">
              {moreCount > 0 ? `More views` : 'All views'}
              {moreCount > 0 && <span className="view-tabs__count">{moreCount}</span>}
              <ChevronDown className="view-tabs__chevron" aria-hidden />
            </button>
          }
        />
      )}
      <button type="button" className="view-tabs__tab view-tabs__add" onClick={() => setSaving(true)}>
        <Plus className="view-tabs__icon" aria-hidden />
        Add view
      </button>
      {trailing && <div className="view-tabs__trailing">{trailing}</div>}
      <SaveViewDialog
        open={saving}
        plural={plural}
        suggestion=""
        onClose={() => setSaving(false)}
        onSave={onSave}
      />
    </div>
  )
}

/** A tab that is a switch (the archived side of the list), styled as one of the strip's tabs. */
export function SwitchTab({
  on,
  onClick,
  icon: Icon,
  count,
  children,
}: {
  on: boolean
  count?: number | null
  onClick: () => void
  icon: typeof Layers
  children: ReactNode
}) {
  return (
    <button type="button" aria-pressed={on} className={cn('view-tabs__tab', on && 'view-tabs__tab--on')} onClick={onClick}>
      <Icon className="view-tabs__icon" aria-hidden />
      {children}
      {on && count != null && <span className="view-tabs__count">{count.toLocaleString()}</span>}
    </button>
  )
}
