import { ArrowRight, Check } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Link } from '@/lib/Link'
import { cn } from '@/lib/utils'
import { ALREADY_DONE, type Guide } from './guide'
import './guide.css'

/**
 * On the home page until the company has done each thing once: what is built,
 * and the one thing worth doing next. Only the next step explains itself and
 * has a button; the others are a line each, and any can be done first.
 */
export function GuidePanel({ guide, onHide }: { guide: Guide; onHide: () => void }) {
  const next = guide.steps.find((step) => !step.done)
  const total = guide.steps.length + ALREADY_DONE
  const done = guide.steps.filter((step) => step.done).length + ALREADY_DONE

  if (!next) {
    return (
      <section className="guide" aria-labelledby="guide-title">
        <div className="guide__head">
          <h2 id="guide-title" className="guide__title">
            {guide.company} runs on Clicker now. You built this.
          </h2>
          <button type="button" className="guide__hide" onClick={onHide}>
            Done with the guide
          </button>
        </div>
        <p className="guide__built">
          {guide.steps.map((step) => `${step.count} ${step.count === 1 ? step.noun : step.nouns.toLowerCase()}`).join(' · ')}
        </p>
      </section>
    )
  }

  return (
    <section className="guide" aria-labelledby="guide-title">
      <div className="guide__head">
        <h2 id="guide-title" className="guide__title">
          Building {guide.company}
        </h2>
        <span className="guide__count">
          {done} of {total}
        </span>
        <button type="button" className="guide__hide" onClick={onHide}>
          Hide
        </button>
      </div>
      <div className="guide__track" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={done} aria-label="Setup">
        <span style={{ width: `${(done / total) * 100}%` }} />
      </div>
      <ol className="guide__steps">
        {guide.steps.map((step) => (
          <li key={step.route} className={cn('guide-step', step === next && 'guide-step--next')}>
            <span className={cn('guide-step__mark', step.done && 'guide-step__mark--done')} aria-hidden>
              {step.done && <Check />}
            </span>
            <div className="guide-step__text">
              <Link to={step.done ? step.route : `${step.route}/new`} className="guide-step__title">
                {step.done ? step.nouns : step.title}
              </Link>
              {step.done && (
                <span className="guide-step__what">
                  {step.named.length === 0 ? step.count.toLocaleString() : step.named.slice(0, 3).join(', ')}
                  {step.named.length > 0 && step.count > 3 && ` and ${step.count - 3} more`}
                </span>
              )}
              {step === next && <span className="guide-step__what">{step.why}</span>}
            </div>
            {step === next && (
              <Button asChild className="h-[var(--control-height)]">
                <Link to={`${step.route}/new`}>
                  Start
                  <ArrowRight aria-hidden />
                </Link>
              </Button>
            )}
          </li>
        ))}
      </ol>
    </section>
  )
}
