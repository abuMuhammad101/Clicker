import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ArrowUp } from 'lucide-react'
import { cn } from '@/lib/utils'
import { completions } from './complete'
import { useSession } from './session'

/**
 * Where a sentence is written. Enter sends, Shift+Enter breaks the line. While typing, it offers ways to finish the
 * sentence that Command is known to understand; Tab or the arrows take one. Up, in an empty box, brings back the
 * last thing said.
 */
export function Composer({ onSay, placeholder, autoFocus, menu = 'above' }: {
  onSay: (text: string) => void
  placeholder: string
  autoFocus?: boolean
  /** Which side the completions open on: whichever has room. */
  menu?: 'above' | 'below'
}) {
  const { home, saying, settling, turns } = useSession()
  const [text, setText] = useState('')
  const [picked, setPicked] = useState(-1)
  const [closed, setClosed] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  const listId = useId()
  const busy = saying != null || settling != null
  const offered = closed ? [] : completions(home?.phrases ?? [], text)

  // One line until it needs more.
  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${element.scrollHeight}px`
  }, [text])

  // Confirming or cancelling a plan uses up its buttons; the next thing to do is write.
  const wasSettling = useRef(false)
  useEffect(() => {
    if (wasSettling.current && settling == null) box.current?.focus()
    wasSettling.current = settling != null
  }, [settling])

  const change = (next: string) => {
    setText(next)
    setPicked(-1)
    setClosed(false)
  }

  const send = (sentence: string) => {
    if (!sentence.trim() || busy) return
    change('')
    onSay(sentence)
  }

  /** A whole sentence goes; one that wants a name or a number waits for it. */
  const take = (phrase: string) => {
    if (phrase.endsWith(' ')) {
      change(phrase)
      box.current?.focus()
    } else send(phrase)
  }

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.nativeEvent.isComposing) return
    if (offered.length > 0 && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      setPicked((current) => (current + step + offered.length + 1 + 1) % (offered.length + 1) - 1)
    } else if (event.key === 'ArrowUp' && !text) {
      const last = turns.findLast((turn) => turn.speaker === 'person')
      if (last) {
        event.preventDefault()
        change(last.text)
        setClosed(true)
      }
    } else if (event.key === 'Tab' && !event.shiftKey && offered.length > 0) {
      event.preventDefault()
      change(offered[Math.max(picked, 0)])
    } else if (event.key === 'Escape' && offered.length > 0) {
      event.stopPropagation()
      setClosed(true)
    } else if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault()
      if (picked >= 0) take(offered[picked])
      else send(text)
    }
  }

  return (
    <div className="composer-slot">
      {offered.length > 0 && (
        <ul id={listId} role="listbox" aria-label="Ways to finish" className={cn('composer-menu', `composer-menu--${menu}`)}>
          {offered.map((phrase, index) => (
            <li
              key={phrase}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === picked}
              className="composer-menu__item"
              onMouseDown={(event) => event.preventDefault()}
              onClick={() => take(phrase)}
            >
              {phrase.trimEnd()}
              {phrase.endsWith(' ') && <span className="composer-menu__more"> …</span>}
            </li>
          ))}
        </ul>
      )}
      <form
        className="composer"
        onSubmit={(event) => {
          event.preventDefault()
          send(text)
        }}
      >
        <textarea
          ref={box}
          rows={1}
          value={text}
          maxLength={500}
          placeholder={placeholder}
          autoFocus={autoFocus}
          aria-label="Ask a question or give a command"
          role="combobox"
          aria-expanded={offered.length > 0}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={picked >= 0 ? `${listId}-${picked}` : undefined}
          className="composer__text"
          onChange={(event) => change(event.target.value)}
          onKeyDown={onKeyDown}
        />
        <button type="submit" className="composer__send" aria-label="Send" disabled={!text.trim() || busy}>
          <ArrowUp aria-hidden />
        </button>
      </form>
    </div>
  )
}
