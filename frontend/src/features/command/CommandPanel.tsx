import { useEffect, useRef } from 'react'
import { ArrowUpRight, Maximize2, Plus, X } from 'lucide-react'
import { navigate } from '@/lib/router'
import { parseListPath, parseRecordPath } from '@/records'
import { COMMAND_PATH, conversationPath, parseCommandPath } from './CommandPage'
import { Composer } from './Composer'
import { Conversation } from './Conversation'
import { PastConversations } from './PastConversations'
import { loadHome, openConversation, say, session, setPanelOpen, startNew, useSession, type Context } from './session'
import './command.css'

/** What is open on the page, for "this one": a record, or the kind a list shows. */
export function contextOf(pathname: string): Context | null {
  if (parseCommandPath(pathname) !== undefined) return null
  const record = parseRecordPath(pathname)
  if (record) return { app_label: record.app_label, model: record.model, ...(typeof record.id === 'number' ? { id: record.id } : {}) }
  const list = parseListPath(pathname)
  return list ? { app_label: list.app_label, model: list.model } : null
}

/**
 * The same conversation beside whatever is on screen (Ctrl J). It knows which record or list is open, so "approve
 * this" needs no name, and what it changes shows on the page behind it at once.
 */
export function CommandPanel({ pathname }: { pathname: string }) {
  const { panelOpen, conversation, turns, saying, error, home } = useSession()
  const panel = useRef<HTMLElement>(null)
  const full = parseCommandPath(pathname) !== undefined

  useEffect(() => {
    const toggle = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'j') {
        event.preventDefault()
        if (parseCommandPath(window.location.pathname) === undefined) setPanelOpen(!session().panelOpen)
      }
    }
    window.addEventListener('keydown', toggle)
    return () => window.removeEventListener('keydown', toggle)
  }, [])
  useEffect(() => {
    if (panelOpen) void loadHome()
  }, [panelOpen])

  if (!panelOpen || full) return null
  const context = contextOf(pathname)
  const send = (text: string) => void say(text, context)
  const talking = turns.length > 0 || saying != null || error != null
  return (
    <aside
      ref={panel}
      className="cmd-panel"
      data-talking={talking || undefined}
      aria-label="Ask Clicker"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && !event.defaultPrevented) setPanelOpen(false)
      }}
    >
      <header className="cmd-panel__head">
        <h2 title={conversation?.title}>{conversation?.title ?? 'Ask Clicker'}</h2>
        {talking && <button type="button" className="cmd-icon-button" aria-label="New conversation" title="New conversation" onClick={startNew}><Plus aria-hidden /></button>}
        <PastConversations onOpen={(id) => void openConversation(id)} />
        <button
          type="button"
          className="cmd-icon-button"
          aria-label="Open full page"
          title="Open full page"
          onClick={() => navigate(conversation ? conversationPath(conversation.id) : COMMAND_PATH)}
        >
          <Maximize2 aria-hidden />
        </button>
        <button type="button" className="cmd-icon-button" aria-label="Close" title="Close" onClick={() => setPanelOpen(false)}><X aria-hidden /></button>
      </header>
      <div className="cmd-panel__body">
        {talking ? <Conversation onSay={send} /> : (
          <ul className="cmd-starters" aria-label="Things to try">
            {home?.starters.map((starter) => <li key={starter}><button type="button" onClick={() => send(starter)}>{starter}<ArrowUpRight aria-hidden /></button></li>)}
          </ul>
        )}
      </div>
      <Composer onSay={send} autoFocus placeholder={context?.id ? 'Ask about this record, or say what to do' : 'Ask a question or give a command'} />
    </aside>
  )
}
