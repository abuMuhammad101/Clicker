import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import type { RecordEnvelope } from '@/types/record'

/**
 * The example bill beside setup: one of each thing they have added, placed by
 * the part its model says it plays (`bill` in the model's guide). It is never
 * saved, and anything not answered stays unknown: nothing is made up but the
 * quantity.
 */
export interface Entry {
  name: string
  detail?: string
  /** Still being typed. */
  draft?: boolean
  record?: RecordEnvelope
}
interface Fact extends Entry {
  /** A decimal string, as money travels. */
  price?: string
  unit?: string
}
export interface Line extends Fact {
  quantity: number
  total?: string
}
export interface Shelf {
  place?: string
  from: string
  to: string
}
export interface Example {
  from?: Entry
  for?: Entry
  by?: Entry
  line?: Line
  shelf?: Shelf
  /** The part the question on screen fills in. */
  asked?: NonNullable<GuideStep['bill']>['part']
  /** There is someone to bill and something to bill for. */
  complete: boolean
}

const QUANTITY = 5
const blank = (value: unknown) => value == null || value === ''
const plain = (value: number) => value.toLocaleString(undefined, { maximumFractionDigits: 3 })

export function exampleBill({
  steps,
  records,
  lives,
  asking,
  word,
}: {
  steps: GuideStep[]
  records: Record<string, RecordEnvelope[]>
  lives: Record<string, Live>
  asking?: GuideStep
  /** Their word for one piece of work, billed for when nothing with a price is. */
  word?: string
}): Example {
  const stepOf = (part: Example['asked']) => steps.find((step) => step.bill?.part === part)

  /** What is being typed, else the record `prefer` picks, else the newest. */
  function entry(part: Example['asked'], prefer?: (record: RecordEnvelope) => boolean): Fact | undefined {
    const step = stepOf(part)
    const live = step && lives[step.route]
    if (!step || !live) return undefined
    const { detail, price, unit } = step.bill!
    const read = (values: Record<string, unknown>, field?: string) =>
      field && !blank(values[field]) ? String(values[field]) : undefined
    const facts = (values: Record<string, unknown>) => ({
      detail: read(values, detail),
      price: read(values, price),
      unit: live.schema.fields[unit ?? '']?.choices?.find((choice) => choice.value === values[unit!])?.label.toLowerCase(),
    })
    const typing = live.values[live.names[0]]
    if (step === asking && !blank(typing)) return { name: String(typing), draft: true, ...facts(live.values) }
    const all = records[step.route] ?? []
    const record = (prefer && all.find(prefer)) ?? all[0]
    return record && { name: record.display, record, ...facts(record.values) }
  }

  // What was counted last, where they are counting: the bill is for that, from there.
  const shelf = stepOf('shelf')
  const live = shelf && lives[shelf.route]
  const counted = Object.entries(live?.values ?? {})
    .filter(([, value]) => Number(value) >= 1)
    .map(([key, value]) => ({ place: key.split(':')[0], thing: key.split(':')[1], count: Number(value) }))
    // Only what is still on the list.
    .filter(({ place, thing }) => {
      const has = (rows: { id: number }[] | undefined, id: string) => !rows || !id || rows.some((row) => String(row.id) === id)
      return has(shelf?.each?.rows, thing) && has(shelf?.per?.rows, place)
    })
  const here = String(live?.place ?? '')
  const held = counted.filter(({ place }) => place === here).at(-1) ?? (shelf === asking ? undefined : counted.at(-1))
  const place = held?.place ?? here

  const from = entry('from', place ? (record) => String(record.id) === place : undefined)
  const sold = entry('line', held ? (record) => String(record.id) === held.thing : undefined)
  const quantity = !sold?.unit || (held && held.count < QUANTITY) ? 1 : QUANTITY
  const cents = sold?.price?.split('.')[1]?.length ?? 0
  const line: Line | undefined = sold
    ? { ...sold, quantity, total: sold.price && (Number(sold.price) * quantity).toFixed(cents) }
    : word
    ? {
        name: word,
        quantity: 1,
        // Only once it is certain that nothing with a price of its own will be asked for.
        detail: steps.length && !stepOf('line') ? `Priced on each ${word.toLowerCase()}` : undefined,
      }
    : undefined

  // Someone who works where the bill is from, when there is one.
  const people = lives[stepOf('by')?.route ?? '']
  const home = stepOf('from')
  const where = people?.names.find((name) => {
    const target = people.schema.fields[name].target
    return target && home && target.app_label === home.app_label && target.model === home.model
  })
  const by = entry('by', where && from?.record ? (record) => record.values[where] === from.record!.id : undefined)
  const customer = entry('for')

  return {
    from,
    for: customer,
    by,
    line,
    shelf: held && { place: from?.name, from: plain(held.count), to: plain(held.count - quantity) },
    asked: asking?.bill?.part,
    complete: Boolean(customer && line && (sold?.price || !stepOf('line'))),
  }
}
