import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import type { RecordEnvelope } from '@/types/record'

/**
 * The page each setup answer is making, worked out from the model's schema and
 * what was asked for: a list (grouped by the first thing each one belongs to)
 * or, when counting, a grid of places. Nothing here knows what is listed.
 */
export interface PreviewRow {
  id: number | 'draft'
  name: string
  /** The words under the name. */
  detail?: string
  /** A price, as a decimal string. */
  price?: string
  record?: RecordEnvelope
}
export interface PreviewGroup {
  title?: string
  rows: PreviewRow[]
}

const blank = (value: unknown) => value == null || value === ''

export function previewList(step: GuideStep, live: Live, records: RecordEnvelope[], typing: boolean): PreviewGroup[] {
  const [lead, ...rest] = live.names
  const fields = live.schema.fields
  const group = rest.find((name) => fields[name].type === 'many_to_one')
  const { price, unit } = step.bill ?? {}
  const choice = (name: string, value: unknown) =>
    fields[name]?.choices?.find((option) => option.value === value)?.label

  function row(id: PreviewRow['id'], name: string, values: Record<string, unknown>): PreviewRow {
    const sold = unit ? choice(unit, values[unit]) : undefined
    const words = rest
      .filter((field) => field !== group && field !== price && field !== unit && !blank(values[field]))
      .map((field) => choice(field, values[field]) ?? String(values[field]))
    return {
      id,
      name,
      detail: [sold && `per ${sold.toLowerCase()}`, ...words].filter(Boolean).join(' · ') || undefined,
      price: price && !blank(values[price]) ? String(values[price]) : undefined,
    }
  }

  const groups = new Map<string, PreviewGroup>()
  const into = (title: string | undefined) => {
    const key = title ?? ''
    if (!groups.has(key)) groups.set(key, { title, rows: [] })
    return groups.get(key)!
  }
  const typed = live.values[lead]
  if (typing && !blank(typed)) {
    // A draft has no label for what it belongs to yet, so it sits at the top on its own.
    into(undefined).rows.push(row('draft', String(typed), live.values))
  }
  for (const record of records) {
    into(group ? (record.labels[group] ?? undefined) : undefined).rows.push({
      ...row(record.id, record.display, record.values),
      record,
    })
  }
  return [...groups.values()]
}

export interface Grid {
  places: { id: number | null; name: string }[]
  rows: { id: number; name: string; unit: string; cells: (string | undefined)[]; total?: string }[]
  /** The place being counted now. */
  at: number | null
}

const plain = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 3 })

export function previewGrid(step: GuideStep, live: Live | undefined): Grid {
  const places = step.per?.rows.length
    ? step.per.rows.map((place) => ({ id: place.id as number | null, name: place.display }))
    : [{ id: null, name: 'In stock' }]
  const rows = (step.each?.rows ?? []).map((thing) => {
    const values = places.map((place) => live?.values[`${place.id ?? ''}:${thing.id}`])
    const counted = values.filter((value) => !blank(value) && !Number.isNaN(Number(value)))
    return {
      id: thing.id,
      name: thing.display,
      unit: thing.hint,
      cells: values.map((value) => (blank(value) || Number.isNaN(Number(value)) ? undefined : plain(Number(value)))),
      total: counted.length ? plain(counted.reduce<number>((sum, value) => sum + Number(value), 0)) : undefined,
    }
  })
  return { places, rows, at: live?.place ?? null }
}
