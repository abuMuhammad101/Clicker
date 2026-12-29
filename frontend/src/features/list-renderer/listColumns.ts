import { tokenPx } from '@/lib/tokens'
import type { ModelSchema } from '@/types/schema'

/**
 * The least a column of this type may be squeezed to. A date or an amount cut with an ellipsis is wrong
 * data ("12 Nov 2…"), not a long name: they keep their whole value (a crore-sized amount included).
 */
const IDENTIFIER_MIN = 140
/** A person's name is read, not skimmed: "Kamran Lashari", not "Kamran L…". */
const PERSON_MIN = 118
/** The initials disc beside a person's name and the gap after it (22px + 8px). */
const PERSON_MARK = 30
const LEAD_MIN = 208
/** A link names another record: enough of it to tell which ("JOB-2026-0041", "Karachi Pharma D…"). */
const LINK_MIN = 148
const TYPE_MIN: Record<string, number> = { date: 116, datetime: 164, currency: 156, decimal: 108 }

/**
 * The least a column may be squeezed to. Text can be cut with an ellipsis, but a chip is a status: cut
 * "Assessed" to "Assessec" and it reads as a typo. A column of chips never goes narrower than its longest
 * label (a rough 7px a letter at 12px, plus the chip's padding and the cell's).
 */
function chipColumnMin(labels: string[], floor: number): number {
  const longest = labels.reduce((max, label) => Math.max(max, label.length), 0)
  // Capped: a very long label ("Examination labour") ellipsizes inside its chip, which is by design; it must
  // not take the room the other columns need in a narrow table (a related list is 660px wide).
  return longest === 0 ? floor : Math.max(floor, Math.min(168, Math.ceil(longest * 7) + 56))
}

/** The least this column may be squeezed to: its type, its role in the row, its chips and its own name. */
export function columnMinFor(schema: ModelSchema, name: string, columnIndex: number): number {
  const field = schema.fields[name]
  const minWidth = tokenPx('--column-min-width', 80)
  const stateLabels = schema.workflow?.field === name ? schema.workflow.states.map((state) => state.label) : []
  const choiceLabels = field.type === 'selection' ? (field.choices ?? []).map((choice) => choice.label) : []
  // A document number (JOB-2026-0001, BILL-2026-00001) is read whole: a mono identifier never wraps or is cut.
  const identifierMin = field.assigned ? IDENTIFIER_MIN : 0
  // The first column is what a row is about (a client, a consumer): it is read whole before anything beside it.
  const leadMin = columnIndex === 0 && !field.assigned && !TYPE_MIN[field.type] ? LEAD_MIN : 0
  // A column's name is read whole too: "Field a…" tells you nothing. 12px text runs about 6.2px a letter,
  // with the cell's padding either side. (The sort arrow only takes room on the column being sorted.)
  const headerMin = Math.ceil(field.label.length * 6.2) + 2 * tokenPx('--cell-padding-x', 12)
  // A person is read whole too, and when the initials mark leads the name it takes its own room.
  const personMin = field.person || field.people ? PERSON_MIN + PERSON_MARK : 0
  const linkMin = columnIndex > 0 && field.type === 'many_to_one' && !personMin ? LINK_MIN : 0
  return chipColumnMin(
    [...stateLabels, ...choiceLabels],
    Math.max(minWidth, TYPE_MIN[field.type] ?? 0, identifierMin, leadMin, headerMin, personMin, linkMin),
  )
}

/** What a narrow table keeps first: what the row is about, then its money and its state, then the rest. */
function columnRank(schema: ModelSchema, names: string[], name: string, index: number): number {
  if (index === 0) return 0
  const field = schema.fields[name]
  // Of several amounts the last is the one the others lead to: a line's amount, a bill's balance.
  // With no money in the row, its last quantity is what it is looked up for.
  const last = (type: string) => names.findLast((other) => schema.fields[other].type === type)
  const lastAmount = last('currency') ?? last('decimal')
  return name === lastAmount || field.tones || schema.workflow?.field === name ? 1 : 2
}

/**
 * A table without the room for its columns shows the ones that fit whole, in the schema's order, never cut ones
 * and never a sideways scroll: a related list beside or under a record, any list on a phone. The money and the
 * state are kept before a description or a date, because they are what the row is looked up for. The rest are one
 * "View all", one open or a wider screen away; the renderer never asks which container it is in.
 */
export function columnsThatFit(schema: ModelSchema, names: string[], available: number): string[] {
  if (!available) return names
  const ranked = names
    .map((name, index) => ({ name, min: columnMinFor(schema, name, index), rank: columnRank(schema, names, name, index) }))
    .sort((a, b) => a.rank - b.rank)
  const kept = new Set<string>()
  let used = 0
  for (const { name, min } of ranked) {
    if (kept.size >= 2 && used + min > available) continue
    kept.add(name)
    used += min
  }
  return names.filter((name) => kept.has(name))
}
