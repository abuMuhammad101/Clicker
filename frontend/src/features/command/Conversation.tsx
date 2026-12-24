import { useEffect, useRef, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { BlockView } from './Blocks'
import { useSession } from './session'
import type { Turn } from './types'

/** What has been said, oldest first. The newest answer is kept in view, from its start. */
export function Conversation({ onSay }: { onSay: (text: string) => void }) {
  const { turns, saying, settling, error, loading } = useSession()
  const end = useRef<HTMLDivElement>(null)
  const last = turns.at(-1)

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'end' })
  }, [last?.id, saying, error])

  if (loading) return <p className="cmd-waiting">Opening…</p>
  return (
    <div className="cmd-turns" role="log" aria-live="polite" aria-busy={saying != null}>
      {turns.map((turn) =>
        turn.speaker === 'person'
          ? <Said key={turn.id} text={turn.text} />
          : <Answer key={turn.id} turn={turn} latest={turn === last && saying == null && settling == null} onSay={onSay} />,
      )}
      {saying != null && (
        <>
          <Said text={saying} />
          <p className="cmd-waiting">Reading your records…</p>
        </>
      )}
      {error && <p className="cmd-error" role="alert">{error}</p>}
      <div ref={end} className="cmd-turns__end" />
    </div>
  )
}

function Said({ text }: { text: string }) {
  return <p className="cmd-said">{text}</p>
}

function Answer({ turn, latest, onSay }: { turn: Turn; latest: boolean; onSay: (text: string) => void }) {
  const [open, setOpen] = useState(false)
  const { steps = [], blocks = [], suggestions = [] } = turn.body ?? {}
  // "Nothing has happened yet" stops being true once the plan is settled; the card says what became of it.
  const settled = blocks.some((block) => block.type === 'plan' && block.status !== 'proposed')
  return (
    <div className="cmd-answer">
      {!settled && <p className="cmd-answer__text">{turn.text}</p>}
      {blocks.map((block, index) => <BlockView key={index} block={block} onSay={onSay} />)}
      {steps.length > 0 && (
        <div className="cmd-steps">
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
            How I read this <ChevronRight className={cn(open && 'cmd-steps__open')} aria-hidden />
          </button>
          {open && <ol>{steps.map((step) => <li key={step}>{step}</li>)}</ol>}
        </div>
      )}
      {latest && suggestions.length > 0 && (
        <ul className="cmd-suggestions">
          {suggestions.map((suggestion) => (
            <li key={suggestion}><button type="button" onClick={() => onSay(suggestion)}>{suggestion}</button></li>
          ))}
        </ul>
      )}
    </div>
  )
}
