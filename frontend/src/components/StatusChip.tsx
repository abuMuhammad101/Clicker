import type { CSSProperties } from 'react'
import { cn } from '@/lib/utils'
import type { Tone } from '@/types/schema'
import './StatusChip.css'

/** Tones whose own shape is the message (a diamond asks for attention, a triangle is trouble): never a ring. */
const SHAPED: Tone[] = ['warning', 'danger', 'critical']

/** The mark that leads a state: its tone's shape, or, along a pipeline, a ring filled as far as it has got. */
export function StateGlyph({ tone = 'neutral', progress }: { tone?: Tone; progress?: number | null }) {
  if (progress == null || SHAPED.includes(tone)) return <span className="status-chip__dot" aria-hidden />
  return <span className="status-chip__ring" style={{ '--p': Math.round(progress * 100) } as CSSProperties} aria-hidden />
}

/**
 * A record's state as a small chip. The tone comes from the schema
 * (Schema.workflow.tones), never from the label: green, amber and red carry
 * meaning here, which is why the accent is violet and never used for a state.
 */
export function StatusChip({
  label,
  tone = 'neutral',
  progress,
  className,
}: {
  label: string
  tone?: Tone
  /** How far along its pipeline the state is, 0 to 1 (`stageProgress`); absent draws the tone's own shape. */
  progress?: number | null
  className?: string
}) {
  return (
    <span className={cn('status-chip', `status-chip--${tone}`, className)} title={label}>
      <StateGlyph tone={tone} progress={progress} />
      {label}
    </span>
  )
}
