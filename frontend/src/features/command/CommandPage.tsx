import { useEffect } from 'react'
import { ArrowUpRight, Plus } from 'lucide-react'
import { navigate } from '@/lib/router'
import { Composer } from './Composer'
import { Conversation } from './Conversation'
import { PastConversations } from './PastConversations'
import { loadHome, openConversation, say, session, startNew, useSession } from './session'
import './command.css'

export const COMMAND_PATH = '/command'
export const conversationPath = (id: number | null) => (id ? `${COMMAND_PATH}/${id}` : COMMAND_PATH)

/** The conversation id in a Command address; null for the front page; undefined when it isn't one. */
export function parseCommandPath(pathname: string): number | null | undefined {
  const match = /^\/command(?:\/(\d+))?\/?$/.exec(pathname)
  return match ? (match[1] ? Number(match[1]) : null) : undefined
}

/** Command with the whole page to itself: one column, the sentence box, and what came back. */
export function CommandPage({ id, onLabelChange }: { id: number | null; onLabelChange: (label: string | null) => void }) {
  const { conversation, turns, saying, loading, error, home } = useSession()

  useEffect(() => {
    void loadHome()
  }, [])
  useEffect(() => {
    if (id) void openConversation(id)
    else if (session().conversation) startNew()
  }, [id])
  const title = conversation?.title ?? null
  useEffect(() => {
    onLabelChange(id && title ? title : 'Ask Clicker')
    return () => onLabelChange(null)
  }, [id, title, onLabelChange])

  const send = async (text: string) => {
    const opened = await say(text)
    if (opened && opened !== id) navigate(conversationPath(opened), { replace: true })
  }

  const talking = turns.length > 0 || saying != null || loading || error != null
  return (
    <div className="cmd-page" data-talking={talking || undefined}>
      <div className="cmd-page__tools">
        {talking && (
          <button type="button" className="cmd-icon-button" aria-label="New conversation" title="New conversation" onClick={() => (id ? navigate(COMMAND_PATH) : startNew())}>
            <Plus aria-hidden />
          </button>
        )}
        <PastConversations onOpen={(next) => navigate(conversationPath(next))} />
      </div>
      {talking ? (
        <div className="cmd-page__scroll"><div className="cmd-column"><Conversation onSay={send} /></div></div>
      ) : (
        <h1 className="cmd-page__title">What do you need done?</h1>
      )}
      <div className="cmd-column cmd-page__composer">
        <Composer key={id ?? 'new'} onSay={send} autoFocus menu={talking ? 'above' : 'below'} placeholder={talking ? 'Ask a follow-up, or say what to do' : 'Ask a question or give a command'} />
        {!talking && (
          <ul className="cmd-starters" aria-label="Things to try">
            {home?.starters.map((starter) => (
              <li key={starter}><button type="button" onClick={() => void send(starter)}>{starter}<ArrowUpRight aria-hidden /></button></li>
            ))}
          </ul>
        )}
      </div>
      {!talking && <p className="cmd-page__foot">Answers come from the records you can open. Nothing changes until you confirm it.</p>}
    </div>
  )
}
