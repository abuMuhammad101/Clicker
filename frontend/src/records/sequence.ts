import { useSyncExternalStore } from 'react'
import { apiGet } from '@/lib/api'
import type { RecordEnvelope } from '@/types/record'
import type { ModelRef } from './paths'

/**
 * The list a record was reached from, as an ordered run of ids, so the record
 * page can offer previous / next. It is the list's own order (its sort,
 * filters and search), not a guess: the list publishes what it has loaded and
 * how to ask for the rest, and the page only steps through it.
 *
 * Nothing here knows a module. A record that is not in the run (reached from
 * Recents, a link, a related list) simply has no arrows.
 */
export interface RecordSequence extends ModelRef {
  /** Ids in list order, from the first row, with no gaps. */
  ids: number[]
  /** How many rows the list holds in all. */
  total: number
  /** The list's query string (filters, search) and ordering, to fetch further pages. */
  query: string
  ordering: string
  pageSize: number
}

let current: RecordSequence | null = null
const listeners = new Set<() => void>()
const emit = () => listeners.forEach((listener) => listener())

/** Called by a page-variant list whenever what it has loaded changes. */
export function publishSequence(next: RecordSequence) {
  // A list scrolled less far than a run we already hold must not shrink it, unless the order really changed.
  const same =
    current &&
    current.app_label === next.app_label &&
    current.model === next.model &&
    current.total === next.total &&
    current.query === next.query &&
    current.ordering === next.ordering &&
    next.ids.every((id, index) => current!.ids[index] === id)
  if (same) return
  current = next
  emit()
}

export function useSequence(): RecordSequence | null {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => current,
    () => null,
  )
}

/** Fetch the page of the run that follows what is held, and append it. */
export async function extendSequence(from: RecordSequence): Promise<RecordSequence | null> {
  const search = new URLSearchParams(from.query)
  search.set('ordering', from.ordering)
  search.set('limit', String(from.pageSize))
  search.set('offset', String(from.ids.length))
  const response = await apiGet<{ count: number; results: RecordEnvelope[] }>(
    `/data/${from.app_label}/${from.model}/?${search.toString()}`,
  )
  const held = current
  if (!held || held.query !== from.query || held.ordering !== from.ordering || held.ids.length !== from.ids.length) return held
  current = { ...held, total: response.count, ids: [...held.ids, ...response.results.map((row) => row.id)] }
  emit()
  return current
}

/** Where a record sits in the run, and its neighbours; null when it is not in it. */
export function placeInSequence(sequence: RecordSequence | null, model: ModelRef, id: number) {
  if (!sequence || sequence.app_label !== model.app_label || sequence.model !== model.model) return null
  const index = sequence.ids.indexOf(id)
  if (index === -1) return null
  return {
    position: index + 1,
    total: sequence.total,
    previous: index > 0 ? sequence.ids[index - 1] : null,
    next: index + 1 < sequence.ids.length ? sequence.ids[index + 1] : null,
    /** There are more rows past those held; stepping forward must fetch them first. */
    more: index + 1 >= sequence.ids.length && sequence.ids.length < sequence.total,
  }
}
