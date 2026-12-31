import { useEffect, useMemo, useRef, useState } from 'react'
import { CornerDownLeft, Plus, Search, SquareTerminal } from 'lucide-react'
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { contextOf } from '@/features/command/CommandPanel'
import { say, setPanelOpen, startNew } from '@/features/command/session'
import { apiGet } from '@/lib/api'
import { currentLocation, navigate } from '@/lib/router'
import { viewingAs } from '@/lib/viewAs'
import { openRecord } from '@/records'
import { ModelIcon } from './ModelIcon'
import { onOpenCommandBar } from './commandBarEvents'
import type { RegistryApp, RegistryModel } from './useRegistry'
import { fetchWaiting, type WaitingGroup } from './waiting'
import './commandBar.css'

interface Hit {
  app_label: string
  model: string
  label: string
  icon?: string | null
  value: number
  display: string
}

const PER_MODEL = 4
const MAX_MODELS = 10

/** Hand a sentence to Command, in a new conversation in the panel. */
function tellCommand(text: string) {
  startNew()
  setPanelOpen(true)
  void say(text, contextOf(currentLocation().pathname))
}

/**
 * Ctrl K: go anywhere, find any record, start anything, from the keyboard.
 * Everything in it comes from the registry (what this user may see and add),
 * the waiting list and each model's own search endpoint; nothing here names
 * a module. Opening a record is an intent, so it lands on whatever surface
 * handles pages.
 */
export function CommandBar({ apps }: { apps: RegistryApp[] | null }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [hits, setHits] = useState<Hit[]>([])
  const [searching, setSearching] = useState(false)
  const [waiting, setWaiting] = useState<WaitingGroup[] | null>(null)
  const request = useRef(0)

  useEffect(() => {
    const toggle = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setOpen((value) => !value)
      }
    }
    window.addEventListener('keydown', toggle)
    const off = onOpenCommandBar(() => setOpen(true))
    return () => {
      window.removeEventListener('keydown', toggle)
      off()
    }
  }, [])

  useEffect(() => {
    if (!open) return
    setQuery('')
    setHits([])
    fetchWaiting()
      .then(setWaiting)
      .catch(() => setWaiting([]))
  }, [open])

  const models = useMemo(
    () =>
      (apps ?? []).flatMap((app) =>
        app.models.map((model) => ({ ...model, app_label: app.app_label, app: model.section ?? app.label })),
      ) as (RegistryModel & { app_label: string; app: string })[],
    [apps],
  )

  useEffect(() => {
    const text = query.trim()
    const id = ++request.current
    if (text.length < 2) {
      setHits([])
      setSearching(false)
      return
    }
    setSearching(true)
    const timer = setTimeout(() => {
      const searched = models.filter((m) => m.nav !== false).slice(0, MAX_MODELS)
      Promise.all(
        searched.map((m) =>
          apiGet<{ value: number; label: string }[]>(
            `/data/${m.app_label}/${m.model}/search/?q=${encodeURIComponent(text)}&limit=${PER_MODEL}`,
          )
            .then((rows) =>
              rows.map((row) => ({ app_label: m.app_label, model: m.model, label: m.label, icon: m.icon, value: row.value, display: row.label })),
            )
            .catch(() => [] as Hit[]),
        ),
      ).then((all) => {
        if (request.current !== id) return
        setHits(all.flat())
        setSearching(false)
      })
    }, 180)
    return () => clearTimeout(timer)
  }, [query, models])

  const text = query.trim().toLowerCase()
  const matches = (label: string) => !text || label.toLowerCase().includes(text)
  const goTo = models.filter((m) => m.nav !== false && matches(`${m.label} ${m.app}`))
  const create = models.filter((m) => m.can_create && m.nav !== false && matches(`new ${m.label_singular}`))
  const todo = (waiting ?? []).filter((g) => matches(`${g.action} ${g.label}`))
  const byModel = hits.reduce<Record<string, Hit[]>>((groups, hit) => {
    ;(groups[hit.label] ??= []).push(hit)
    return groups
  }, {})

  const run = (action: () => void) => {
    setOpen(false)
    action()
  }

  return (
    <CommandDialog open={open} onOpenChange={setOpen} title="Command bar" description="Go anywhere, find a record, or start something" className="command-bar">
      <Command shouldFilter={false} loop>
        <CommandInput
          placeholder="Search, go somewhere, or say what you need"
          value={query}
          onValueChange={setQuery}
        />
        <CommandList className="command-bar__list">
          {/* Anything that is a sentence rather than a name goes to Command, beside the page that is open. */}
          {text.split(/\s+/).length >= 2 && !viewingAs() && (
            <CommandGroup heading="Ask Clicker">
              <CommandItem value="ask" onSelect={() => run(() => tellCommand(query.trim()))}>
                <SquareTerminal className="command-bar__icon" aria-hidden />
                <span className="command-bar__label">{query.trim()}</span>
                <CornerDownLeft className="command-bar__enter" aria-hidden />
              </CommandItem>
            </CommandGroup>
          )}
          <CommandEmpty>{searching ? 'Searching…' : text.length < 2 ? 'Type to search.' : `Nothing matches “${query.trim()}”.`}</CommandEmpty>

          {todo.length > 0 && (
            <CommandGroup heading="Waiting for you">
              {todo.slice(0, 4).map((group) => (
                <CommandItem
                  key={`w-${group.app_label}-${group.model}-${group.action}`}
                  value={`w-${group.app_label}-${group.model}-${group.action}`}
                  onSelect={() =>
                    run(() =>
                      group.count === 1
                        ? openRecord({ app_label: group.app_label, model: group.model }, group.records[0].id)
                        : navigate(`/${group.app_label}/${group.model}`),
                    )
                  }
                >
                  <span className="command-bar__count">{group.count}</span>
                  <span>
                    {group.action} · {group.count === 1 ? group.records[0].display : group.label}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          )}

          {Object.entries(byModel).map(([label, rows]) => (
            <CommandGroup key={label} heading={label}>
              {rows.map((hit) => (
                <CommandItem
                  key={`r-${hit.app_label}-${hit.model}-${hit.value}`}
                  value={`r-${hit.app_label}-${hit.model}-${hit.value}`}
                  onSelect={() => run(() => openRecord({ app_label: hit.app_label, model: hit.model }, hit.value))}
                >
                  <ModelIcon name={hit.icon ?? undefined} className="command-bar__icon" />
                  <span className="command-bar__label">{hit.display}</span>
                  <CornerDownLeft className="command-bar__enter" aria-hidden />
                </CommandItem>
              ))}
            </CommandGroup>
          ))}

          {goTo.length > 0 && (
            <CommandGroup heading="Go to">
              {goTo.slice(0, text ? 5 : 8).map((m) => (
                <CommandItem key={`g-${m.route}`} value={`g-${m.route}`} onSelect={() => run(() => navigate(m.route))}>
                  <ModelIcon name={m.icon ?? undefined} className="command-bar__icon" />
                  <span className="command-bar__label">{m.label}</span>
                  <span className="command-bar__hint">{m.app}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          )}

          {create.length > 0 && (
            <CommandGroup heading="Create">
              {create.slice(0, text ? 4 : 5).map((m) => (
                <CommandItem
                  key={`c-${m.route}`}
                  value={`c-${m.route}`}
                  onSelect={() => run(() => openRecord({ app_label: m.app_label, model: m.model }, 'new'))}
                >
                  <Plus className="command-bar__icon" aria-hidden />
                  <span className="command-bar__label">New {m.label_singular.toLowerCase()}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          )}
        </CommandList>
        <div className="command-bar__foot">
          <Search className="size-3.5" aria-hidden /> ↵ to choose, Esc to close.
        </div>
      </Command>
    </CommandDialog>
  )
}
