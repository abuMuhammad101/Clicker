import { useRef, useState, type ReactNode } from 'react'
import { ChevronDown, Ellipsis, Plus, Trash2, type LucideIcon } from 'lucide-react'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { SavedView } from '@/lib/listQuery'
import { toast } from '@/lib/toast'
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
  const [doomed, setDoomed] = useState<SavedView | null>(null)
  const [optionsOpen, setOptionsOpen] = useState(false)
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

  const tab = (key: string, label: string, view: SavedView | null) => {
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
        {tab('all', `All ${plural}`, null)}
        {tabs.map((view) => [
          tab(view.id, view.label, view),
          // The open view's own options, beside its name. A module's view can't be removed, so has none.
          view.editable && !archived && view.id === activeId && (
            <Popover key={`${view.id}-options`} open={optionsOpen} onOpenChange={setOptionsOpen}>
              <PopoverTrigger asChild>
                <button type="button" className="view-tabs__options" aria-label={`Options for ${view.label}`} title="View options">
                  <Ellipsis aria-hidden />
                </button>
              </PopoverTrigger>
              <PopoverContent align="start" className="save-view__menu view-tabs__menu">
                <button
                  type="button"
                  className="save-view__item view-tabs__delete"
                  onClick={() => {
                    setOptionsOpen(false)
                    setDoomed(view)
                  }}
                >
                  <Trash2 aria-hidden />
                  <span>Delete view…</span>
                </button>
              </PopoverContent>
            </Popover>
          ),
        ])}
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
          onDelete={setDoomed}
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
      <AlertDialog open={doomed !== null} onOpenChange={(open) => !open && setDoomed(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete the view “{doomed?.label}”?</AlertDialogTitle>
            <AlertDialogDescription>
              {doomed?.shared ? 'It goes for everyone you shared it with. ' : ''}
              Your {plural} stay as they are; only this way of looking at them is removed.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Go back</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                if (doomed) void onDelete(doomed).catch(() => toast({ message: 'Couldn’t delete the view. Try again.' }))
              }}
            >
              Delete view
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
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
  icon: LucideIcon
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
