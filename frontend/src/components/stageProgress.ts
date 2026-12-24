import type { WorkflowSchema } from '@/types/schema'

/** A path this long is a pipeline: how far along matters, not only which state. Shorter ones read by name alone. */
const PIPELINE_STEPS = 4

/**
 * How far along its path a state is, 0 to 1, for the ring in its chip. Null when a ring would say nothing: a short
 * path, or a state off it (Cancelled, Written off), which has left the pipeline rather than got somewhere on it.
 */
export function stageProgress(workflow: Pick<WorkflowSchema, 'path'> | null | undefined, state: string): number | null {
  if (!workflow || workflow.path.length < PIPELINE_STEPS) return null
  const at = workflow.path.indexOf(state)
  return at === -1 ? null : at / (workflow.path.length - 1)
}
