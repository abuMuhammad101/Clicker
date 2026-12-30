import { useState } from 'react'
import { Dialog as DialogPrimitive } from 'radix-ui'
import { Clock3, X } from 'lucide-react'
import { relativeTime } from '@/lib/dates'
import { forgetConversation, loadHome, useSession } from './session'

const WEEK = 7 * 24 * 3600 * 1000

/** Everything talked about before, to pick up or to forget. */
export function PastConversations({ onOpen }: { onOpen: (id: number) => void }) {
  const { home, conversation } = useSession()
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const all = home?.conversations ?? []
  const found = all.filter((c) => c.title.toLowerCase().includes(query.trim().toLowerCase()))
  const isRecent = (at: string) => Date.now() - new Date(at).getTime() < WEEK
  const groups = [
    { label: 'This week', rows: found.filter((c) => isRecent(c.updated_at)) },
    { label: 'Earlier', rows: found.filter((c) => !isRecent(c.updated_at)) },
  ].filter((group) => group.rows.length > 0)

  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next)
        setQuery('')
        if (next) void loadHome()
      }}
    >
      <DialogPrimitive.Trigger asChild>
        <button type="button" className="cmd-icon-button" aria-label="Past conversations" title="Past conversations"><Clock3 aria-hidden /></button>
      </DialogPrimitive.Trigger>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="cmd-past__scrim" />
        <DialogPrimitive.Content className="cmd-past" aria-describedby={undefined}>
          <header className="cmd-past__head">
            <DialogPrimitive.Title>Past conversations</DialogPrimitive.Title>
            <DialogPrimitive.Close className="cmd-icon-button" aria-label="Close">
              <X aria-hidden />
            </DialogPrimitive.Close>
          </header>
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search past conversations" aria-label="Search past conversations" />
          <div className="cmd-past__list">
            {groups.length === 0 && <p>{all.length ? 'Nothing matches.' : 'No conversations yet.'}</p>}
            {groups.map((group) => (
              <section key={group.label} aria-label={group.label}>
                <h3>{group.label}</h3>
                <ul>
                  {group.rows.map((row) => (
                    <li key={row.id} data-current={row.id === conversation?.id || undefined}>
                      <button
                        type="button"
                        className="cmd-past__open"
                        onClick={() => {
                          setOpen(false)
                          onOpen(row.id)
                        }}
                      >
                        <span>{row.title}</span>
                        <time dateTime={row.updated_at}>{relativeTime(row.updated_at)}</time>
                      </button>
                      <button type="button" className="cmd-past__forget" aria-label={`Forget “${row.title}”`} title="Forget this conversation" onClick={() => void forgetConversation(row.id)}>
                        <X aria-hidden />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
