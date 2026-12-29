import { ArrowRight, Check, Lightbulb, X } from 'lucide-react'
import { useState } from 'react'
import { Link } from '@/lib/Link'
import { parseListPath, parseRecordPath } from '@/records'
import type { Guide } from './guide'
import './guide.css'

/**
 * One line at the top of the screen a step is about, while the guide is on:
 * how to do it, then, once it is done, what was done and what comes next.
 * It never covers anything or takes the focus, and closing it is remembered
 * for that screen until the page is reloaded.
 */
export function GuideTip({ guide, pathname }: { guide: Guide; pathname: string }) {
  const [closed, setClosed] = useState<string[]>([])
  const here = parseRecordPath(pathname) ?? parseListPath(pathname)
  const step = here && guide.steps.find((s) => s.app_label === here.app_label && s.model === here.model)
  if (!step || closed.includes(step.route)) return null
  const next = guide.steps.find((s) => !s.done)
  // Everything is done: the home page says so, and these screens are just screens again.
  if (!next) return null

  return (
    <div className="guide-tip" role="status">
      {step.done ? <Check className="guide-tip__icon guide-tip__icon--done" aria-hidden /> : <Lightbulb className="guide-tip__icon" aria-hidden />}
      <p className="guide-tip__text">
        {step.done ? (
          <>
            <strong>{step.named[0]}</strong> is in. {step.tip}
          </>
        ) : (
          step.tip
        )}
      </p>
      {step.done && (
        <Link to={`${next.route}/new`} className="guide-tip__next">
          Next: {next.title.charAt(0).toLowerCase() + next.title.slice(1)}
          <ArrowRight aria-hidden />
        </Link>
      )}
      <button type="button" className="guide-tip__close" aria-label="Close tip" onClick={() => setClosed((all) => [...all, step.route])}>
        <X aria-hidden />
      </button>
    </div>
  )
}
