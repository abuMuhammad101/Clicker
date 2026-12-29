import { Check, Clock, LockKeyhole, X } from 'lucide-react'
import { useLayoutEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import type { RecordWorkflow } from '@/types/record'
import type { WorkflowSchema, WorkflowState, WorkflowTransition } from '@/types/schema'
import './WorkflowBar.css'

/**
 * A record's workflow, under its header: where it is (a stepper along the
 * schema's `path`), and what happens next, in words, with one primary
 * button. Props in, events out: it never calls the API itself.
 *
 * Only transitions the user's schema allows ever appear, and only the ones
 * available on this record now. A step that belongs to someone else is
 * never a disabled button; it's a sentence saying whose it is ("Waiting for
 * a Manager to approve or reject this adjustment.").
 */
/**
 * Which of the available transitions leads, and which wait. The lead is the next step forward; a step that ends
 * that leaves the path or ends in a danger-toned state (Cancelled, Rejected) never leads, even when it is the only one left: it is offered, but
 * quietly. Exported so the bar, the dock and the header's action all pick the same one.
 */
export function chooseSteps(workflow: WorkflowSchema, state: string, available: WorkflowTransition[]) {
  const ahead = (t: WorkflowTransition) => workflow.path.indexOf(t.to) > workflow.path.indexOf(state)
  // Leaving the main line (Cancelled, Rejected) or ending in a danger tone: never the lead.
  const destructive = (t: WorkflowTransition) => !workflow.path.includes(t.to) || stateOf(workflow, t.to).tone === 'danger'
  const primary = available.find((t) => ahead(t) && !destructive(t)) ?? available.find((t) => !destructive(t))
  return { primary, secondary: available.filter((t) => t !== primary), destructive }
}

export function WorkflowBar({
  workflow,
  state,
  status,
  verboseName,
  running = null,
  dirty = false,
  primaryElsewhere = false,
  onRun,
}: {
  workflow: WorkflowSchema
  /** The record's state value; for a new record, the field's default. */
  state: string
  /** The record's envelope `workflow`. Absent for a record not saved yet. */
  status?: RecordWorkflow
  verboseName: string
  /** The transition being run, if any. */
  running?: string | null
  /** Unsaved edits: transitions wait until they're saved. */
  dirty?: boolean
  /** The container shows the leading step as a button of its own (the page's header): the bar keeps the rest. */
  primaryElsewhere?: boolean
  onRun?: (transition: WorkflowTransition) => void
}) {
  const available = status
    ? workflow.transitions.filter((t) => status.available.includes(t.name))
    : []
  const { primary, secondary, destructive } = chooseSteps(workflow, state, available)

  return (
    <div className="workflow-bar">
      <Stepper workflow={workflow} state={state} />
      <div className="workflow-bar__next">
        <NextStep
          workflow={workflow}
          state={state}
          status={status}
          verboseName={verboseName}
          available={available}
          primary={primary}
          dirty={dirty}
        />
        {status && !dirty && available.length > 0 && (
          <div className="workflow-bar__actions">
            {secondary.map((t) => (
              <Button
                key={t.name}
                type="button"
                variant={destructive(t) ? 'ghost' : 'outline'}
                disabled={running != null}
                onClick={() => onRun?.(t)}
                className={cn('h-[var(--control-height)]', destructive(t) && 'workflow-action--danger')}
              >
                {running === t.name ? `${t.label}…` : t.label}
              </Button>
            ))}
            {primary && !primaryElsewhere && (
              <Button
                type="button"
                disabled={running != null}
                onClick={() => onRun?.(primary)}
                className="h-[var(--control-height)]"
              >
                {running === primary.name ? `${primary.label}…` : primary.label}
              </Button>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

export function NextStep({
  workflow,
  state,
  status,
  verboseName,
  available,
  primary,
  dirty,
}: {
  workflow: WorkflowSchema
  state: string
  status?: RecordWorkflow
  verboseName: string
  available: WorkflowTransition[]
  primary?: WorkflowTransition
  dirty: boolean
}) {
  // Not saved yet: say where it starts and, before anyone commits to it,
  // what comes after (for a reduction: who it will go to).
  if (!status) {
    const first = stateOf(workflow, state)
    const next = workflow.transitions.find((t) => t.from.includes(state))
    return (
      <Sentence
        lead={`Starts as ${first.label}.`}
        detail={next ? [`Then: ${next.label}.`, next.hint].filter(Boolean).join(' ') : null}
      />
    )
  }
  if (available.length > 0) {
    if (dirty) {
      return (
        <Sentence
          lead={`Save your changes before you ${either(available)}.`}
          detail={primary?.hint}
        />
      )
    }
    // The way forward is shut and only a way out is open: what is missing is the news, not the way out.
    if (!primary && status.held_back?.length) return <Sentence lead={status.held_back.join(' ')} />
    const missing = (primary && status.gates?.[primary.name]?.problems) || []
    if (primary && missing.length > 0) {
      return (
        <Sentence
          lead={`Check this before you ${either([primary])}.`}
          detail={missing.map((problem) => problem.text).join(' ')}
        />
      )
    }
    return (
      <Sentence
        lead={`Ready to ${either(available)}.`}
        detail={[primary?.hint, ...(status.held_back ?? [])].filter(Boolean).join(' ') || null}
      />
    )
  }
  if (status.waiting) {
    return <Sentence icon={Clock} lead={status.waiting} detail={status.locked_reason} />
  }
  if (status.locked_reason) {
    return <Sentence icon={LockKeyhole} lead={status.locked_reason} detail={status.held_back?.join(' ') || null} />
  }
  return <Sentence lead={`This ${verboseName} is ${stateOf(workflow, state).label.toLowerCase()}.`} />
}

function Sentence({
  icon: Icon,
  lead,
  detail,
}: {
  icon?: typeof Clock
  lead: string
  detail?: string | null
}) {
  return (
    <div className="workflow-bar__sentence">
      <p className="workflow-bar__lead">
        {Icon && <Icon className="workflow-bar__lead-icon" aria-hidden />}
        {lead}
      </p>
      {detail && <p className="workflow-bar__detail">{detail}</p>}
    </div>
  )
}

type Step = { state: WorkflowState; status: 'done' | 'current' | 'todo' | 'exit' }

/**
 * The path, with the record's place on it. An exit (Cancelled, Rejected)
 * replaces the rest of the path after the step it left from, so the stepper
 * shows how far it got, not steps it will never reach.
 */
export function stepsFor(workflow: WorkflowSchema, state: string): Step[] {
  const at = workflow.path.indexOf(state)
  if (at >= 0) {
    return workflow.path.map((value, i) => ({
      state: stateOf(workflow, value),
      status: i < at ? 'done' : i === at ? 'current' : 'todo',
    }))
  }
  const exit = stateOf(workflow, state)
  const leftFrom = exit.after ? workflow.path.indexOf(exit.after) : -1
  return [
    ...workflow.path.slice(0, leftFrom + 1).map((value) => ({ state: stateOf(workflow, value), status: 'done' as const })),
    { state: exit, status: 'exit' },
  ]
}

function Stepper({ workflow, state }: { workflow: WorkflowSchema; state: string }) {
  const steps = stepsFor(workflow, state)
  const last = steps.length - 1
  const list = useRef<HTMLOListElement>(null)
  // A long pipeline (ten stages) can be wider than the form. Rather than overflow the card or wrap into two
  // lines, only the current step keeps its label and the rest are markers (their names stay on hover and for
  // screen readers). It turns on only when the full stepper does not fit, and off again when it does.
  const [compact, setCompact] = useState(false)
  const fullWidth = useRef(0)
  useLayoutEffect(() => {
    const element = list.current
    const container = element?.parentElement
    if (!element || !container) return
    const fit = () => {
      if (!compact) {
        if (element.scrollWidth > container.clientWidth + 1) {
          fullWidth.current = element.scrollWidth
          setCompact(true)
        }
      } else if (container.clientWidth >= fullWidth.current) {
        setCompact(false)
      }
    }
    fit()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(fit)
    observer.observe(container)
    return () => observer.disconnect()
  }, [compact, steps.length])
  return (
    <ol ref={list} className={cn('workflow-steps', compact && 'workflow-steps--compact')} aria-label="Progress">
      {steps.map((step, i) => (
        <li
          key={step.state.value}
          title={step.state.label}
          className={cn('workflow-step', `workflow-step--${step.status}`, `workflow-step--${step.state.tone}`)}
          aria-current={step.status === 'current' || step.status === 'exit' ? 'step' : undefined}
        >
          <span className="workflow-step__marker" aria-hidden>
            {step.status === 'done' && <Check />}
            {step.status === 'exit' && <X />}
            {step.status === 'current' && i === last && step.state.tone === 'positive' && <Check />}
          </span>
          <span className="workflow-step__label">{step.state.label}</span>
          {i < last && <span className="workflow-step__line" aria-hidden />}
        </li>
      ))}
    </ol>
  )
}

export function stateOf(workflow: WorkflowSchema, value: string): WorkflowState {
  return workflow.states.find((s) => s.value === value) ?? { value, label: value, tone: 'neutral' }
}

/** ['Post', 'Cancel'] → 'post or cancel'. */
/** 'gate out or cancel this job': the server's phrases, merged when they end on the same record. */
function either(transitions: WorkflowTransition[]) {
  const phrases = transitions.map((t) => t.phrase ?? t.label.charAt(0).toLowerCase() + t.label.slice(1))
  if (phrases.length < 2) return phrases[0] ?? ''
  const split = phrases.map((p) => p.split(' this '))
  const tails = new Set(split.map((parts) => (parts.length > 1 ? parts.slice(1).join(' this ') : null)))
  if (tails.size === 1 && !tails.has(null)) {
    const verbs = split.map((parts) => parts[0])
    return `${verbs.length < 2 ? verbs[0] : `${verbs.slice(0, -1).join(', ')} or ${verbs[verbs.length - 1]}`} this ${[...tails][0]}`
  }
  return `${phrases.slice(0, -1).join(', ')} or ${phrases[phrases.length - 1]}`
}
