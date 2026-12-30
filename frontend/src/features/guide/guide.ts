import { useCallback, useEffect, useState } from 'react'
import { apiGet } from '@/lib/api'
import { usePreference } from '@/lib/usePreference'
import { viewingAs } from '@/lib/viewAs'
import { useRecordChanged } from '@/records'

export interface GuideRow {
  id: number
  display: string
  hint: string
}

/** One step, as backend/foundation/guide.py writes it from the model's own declaration. */
export interface GuideStep {
  app_label: string
  model: string
  route: string
  icon: string | null
  title: string
  why: string
  tip: string
  /** The question setup asks for it; empty when the step belongs on its own screen. */
  ask: string
  count: number
  done: boolean
  noun: string
  nouns: string
  /** The newest few, by name. */
  named: string[]
  quick: string[]
  preset: Record<string, unknown>
  /** What its preview is called during setup. */
  tab: string
  /** Where its answer goes on the example bill, and which of its fields fill it in. */
  bill?: { part: 'from' | 'for' | 'by' | 'line' | 'shelf'; detail?: string; price?: string; unit?: string } | null
  each?: { field: string; rows: GuideRow[] }
  per?: { field: string; rows: GuideRow[] }
}

export interface Guide {
  company: string
  steps: GuideStep[]
}

export const fetchGuide = () => apiGet<Guide>('/guide/')

/** Naming the company and choosing how it works are steps too, and both are behind anyone who sees this. */
export const ALREADY_DONE = 2

/**
 * Where the owner is, read again whenever a record is saved. Null when there
 * is nothing to guide: not an owner, viewing as someone else, or put away.
 */
export function useGuide() {
  const [guide, setGuide] = useState<Guide | null>(null)
  const { value, ready, set } = usePreference<{ hidden: boolean }>('guide', { hidden: false })

  const read = useCallback(() => {
    if (viewingAs()) return
    fetchGuide()
      .then(setGuide)
      // A convenience: without it the app is simply unguided.
      .catch(() => {})
  }, [])
  useEffect(read, [read])
  useRecordChanged(read)

  const shown = ready && !value.hidden && guide && guide.steps.length > 0 ? guide : null
  return { guide: shown, hide: () => set({ hidden: true }) }
}
