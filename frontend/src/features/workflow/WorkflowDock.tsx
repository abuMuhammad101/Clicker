import { Check, ChevronDown, ChevronRight, X } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { usePreference } from '@/lib/usePreference'
import { cn } from '@/lib/utils'
import type { RecordWorkflow } from '@/types/record'
import type { WorkflowSchema, WorkflowTransition } from '@/types/schema'
import { chooseSteps, NextStep, stateOf, stepsFor } from './WorkflowBar'
import './WorkflowDock.css'

/** "since 13 Dec" for anything older than a day, "today" otherwise: a quiet fact, never a countdown. */
function inStage(since: string) {
  const then = new Date(since)
  if (Number.isNaN(then.getTime())) return null
  const days = Math.floor((Date.now() - then.getTime()) / 86_400_000)
  if (days < 1) return 'since today'
  return `${days} ${days === 1 ? 'day' : 'days'} in stage`
}

/**
 * A record's workflow as a small card docked at the foot of the record's tabs column: where it is (a ring and a
 * segment per step), what happens next in words, and its buttons. Collapsed it is that and nothing more;
 * open, it is the path as a checklist. It is the same logic as `WorkflowBar` (the same available transitions,
 * the same sentences for what is someone else's, locked or waiting, the same "save first" rule), drawn for a
 * container that has a column to dock in; a drawer keeps the bar. Props in, events out: it never calls the
 * API itself, and it never says which model it is for.
 */
export function WorkflowDock({
  workflow,
  state,
  status,
  verboseName,
  storageKey,
  running = null,
  dirty = false,
  primaryElsewhere = false,
  layout = 'card',
  onRun,
}: {
  workflow: WorkflowSchema
  state: string
  status?: RecordWorkflow
  verboseName: string
  /** Where the person's open/collapsed choice is kept (per model, per person). */
  storageKey: string
  running?: string | null
  dirty?: boolean
  /** The container shows the leading step as a button of its own (the page's header): the dock keeps the rest. */
  primaryElsewhere?: boolean
  /**
   * `row`: with room (the card's own width, not the screen's) the card is one line: the stage and its place on
   * the path, what happens next beside it, the buttons at the right, the rail under all of it. Without room it
   * is the card. The card measures itself; it is never told where it is.
   * `line`: a record being edited. The stage and its place on the path in one quiet line, with what the next
   * step means for this record, and no buttons: moving a record along is done from reading it, not editing it.
   */
  layout?: 'card' | 'row' | 'line'
  onRun?: (transition: WorkflowTransition) => void
}) {
  const { value: open, set: setOpen } = usePreference<boolean>(storageKey, false)
  // Folded earlier and later steps stay folded until asked for, per visit.
  const [all, setAll] = useState(false)

  const available = status ? workflow.transitions.filter((t) => status.available.includes(t.name)) : []
  const { primary, secondary, destructive } = chooseSteps(workflow, state, available)

  const steps = stepsFor(workflow, state)
  const current = steps.findIndex((s) => s.status === 'current' || s.status === 'exit')
  const at = Math.max(current, 0)
  const exited = steps[at]?.status === 'exit'
  const total = workflow.path.length
  const here = stateOf(workflow, state)
  const finished = !exited && at === steps.length - 1 && here.tone === 'positive'
  const percent = exited ? 100 : Math.round(((finished ? total : at) / total) * 100)

  // Which rows show: the last step done, the current one and the next; the rest fold into a line each.
  const keepFrom = all ? 0 : Math.max(0, at - 1)
  const keepTo = all ? steps.length : at + 2
  const before = steps.slice(0, keepFrom)
  const after = steps.slice(keepTo)
  const shown = steps.slice(keepFrom, keepTo)

  const sub = [
    exited
      ? `Left after ${stateOf(workflow, workflow.path[Math.max(0, steps.length - 2)]).label}`
      : finished
        ? 'Complete'
        : `Step ${at + 1} of ${total}`,
    status?.since && !finished ? inStage(status.since) : null,
  ]
    .filter(Boolean)
    .join(' · ')

  if (layout === 'line') {
    const note = status?.locked_reason ?? primary?.hint ?? null
    return (
      <section className={cn('workflow-dock workflow-dock--line', exited && `workflow-dock--${here.tone}`)} aria-label="Workflow">
        <p className="workflow-dock__line-state">{here.label}</p>
        <p className="workflow-dock__line-sub">{sub}</p>
        {note && <p className="workflow-dock__line-note">{note}</p>}
      </section>
    )
  }

  const actions =
    status && !dirty && available.length > 0 ? (
      <div className="workflow-dock__actions">
        {primary && !primaryElsewhere && (
          <Button
            type="button"
            disabled={running != null}
            onClick={() => onRun?.(primary)}
            className="workflow-dock__primary h-[var(--control-height)]"
          >
            {running === primary.name ? `${primary.label}…` : primary.label}
          </Button>
        )}
        {secondary.map((t) => (
          <Button
            key={t.name}
            type="button"
            variant="ghost"
            disabled={running != null}
            onClick={() => onRun?.(t)}
            className={cn('h-[var(--control-height)]', destructive(t) && 'workflow-action--danger')}
          >
            {running === t.name ? `${t.label}…` : t.label}
          </Button>
        ))}
      </div>
    ) : null

  const card = (
    <section
      className={cn(
        'workflow-dock',
        layout === 'row' && 'workflow-dock--row',
        open && 'workflow-dock--open',
        exited && `workflow-dock--${here.tone}`,
      )}
      aria-label="Workflow"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) setOpen(false)
      }}
    >
      <header className="workflow-dock__head">
        <span className="workflow-dock__ring" style={{ ['--p' as string]: percent }} aria-hidden>
          <span className="workflow-dock__ring-core">
            {exited ? <X /> : finished ? <Check /> : `${at + 1}/${total}`}
          </span>
        </span>
        <div className="workflow-dock__title">
          <p className="workflow-dock__state">{here.label}</p>
          <p className="workflow-dock__sub" title={status?.since ? new Date(status.since).toLocaleString() : undefined}>
            {sub}
          </p>
        </div>
        <button
          type="button"
          className="workflow-dock__toggle"
          aria-expanded={open}
          aria-label={open ? 'Collapse workflow' : 'Show the whole path'}
          onClick={() => setOpen(!open)}
        >
          <ChevronDown aria-hidden />
        </button>
      </header>

      <div className="workflow-dock__segments" aria-hidden>
        {workflow.path.map((value, i) => (
          <i key={value} className={cn(i <= (exited ? steps.length - 2 : at) && 'is-on')} />
        ))}
      </div>

      {open && (
        <ol className="workflow-dock__steps" aria-label="Progress">
          {before.length > 0 && (
            <li className="workflow-dock__fold">
              <button type="button" onClick={() => setAll(true)}>
                <ChevronRight aria-hidden />
                {before.length} {before.length === 1 ? 'step' : 'steps'} done
                <span>{before.map((s) => s.state.label).join(', ')}</span>
              </button>
            </li>
          )}
          {shown.map((step) => (
            <li
              key={step.state.value}
              className={cn('workflow-dock__step', `workflow-dock__step--${step.status}`)}
              aria-current={step.status === 'current' || step.status === 'exit' ? 'step' : undefined}
            >
              <span className="workflow-dock__mark" aria-hidden>
                {step.status === 'done' && <Check />}
                {step.status === 'exit' && <X />}
              </span>
              {step.state.label}
            </li>
          ))}
          {after.length > 0 && (
            <li className="workflow-dock__fold">
              <button type="button" onClick={() => setAll(true)}>
                <ChevronRight aria-hidden />
                {after.length} more
                <span>{after.map((s) => s.state.label).join(', ')}</span>
              </button>
            </li>
          )}
        </ol>
      )}

      <div className="workflow-dock__next">
        <NextStep
          workflow={workflow}
          state={state}
          status={status}
          verboseName={verboseName}
          available={available}
          primary={primary}
          dirty={dirty}
        />
      </div>
      {actions}
    </section>
  )
  return layout === 'row' ? <div className="workflow-dock-frame">{card}</div> : card
}
