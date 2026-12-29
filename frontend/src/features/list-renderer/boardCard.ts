import { formatDate } from '@/lib/dates'
import { formatMoney, formatMoneyCompact } from '@/lib/money'
import { isVisible } from '@/lib/visibility'
import type { RecordEnvelope } from '@/types/record'
import type { FieldSchema, ModelSchema, Tone } from '@/types/schema'

/** What a card says about its record, already in words. Empty values are simply not there. */
export interface BoardCardContent {
  title: string
  identifier: string | null
  person: string | null
  subtitle: string | null
  chips: { name: string; label: string; tone: Tone }[]
  date: { label: string; text: string } | null
  /** "11 days in stage": the first whole number, read with its own label. */
  count: string | null
  countLabel: string | null
  amount: { label: string; short: string; exact: string } | null
}

const TEXT = ['text', 'email', 'phone']

/** "11 days in stage", "1 day in stage": the label read as a phrase. One that names its unit ("Oldest overdue (days)") gives that. */
function counted(value: number, label: string) {
  const unit = label.match(/\((\w+)\)$/)?.[1]
  if (unit) return `${value.toLocaleString()} ${value === 1 ? unit.replace(/s$/, '') : unit}`
  return `${value.toLocaleString()} ${value === 1 ? label.replace(/^(\w+[^s\s])s\b/, '$1') : label}`
}

/**
 * A card is the list's own columns, placed by what they are: the lead column is the title, a document number the
 * tag over it, a person their initials, a toned choice a chip, the first date, whole number and amount the foot.
 * By type and role only, so any model with a grouping has a board and choosing columns chooses the card.
 */
export function boardCard(schema: ModelSchema, columns: string[], record: RecordEnvelope): BoardCardContent {
  const shown = columns.filter((name) => {
    const field = schema.fields[name]
    return field && isVisible(field, record.values) && record.values[name] != null && record.values[name] !== ''
  })
  const [lead] = columns
  const rest = shown.filter((name) => name !== lead)
  const first = (match: (field: FieldSchema) => boolean) => rest.find((name) => match(schema.fields[name])) ?? null
  const text = (name: string | null) => {
    if (!name) return null
    if (record.restricted?.[name]) return 'Restricted'
    return schema.fields[name].type === 'many_to_one' ? record.labels[name] : String(record.values[name])
  }

  const identifier = first((f) => !!f.assigned)
  const person = first((f) => !!(f.person || f.people))
  const subtitle = first((f) => !f.assigned && !f.person && !f.people && (TEXT.includes(f.type) || f.type === 'many_to_one'))
  const date = first((f) => f.type === 'date')
  const count = first((f) => f.type === 'integer')
  const amount = first((f) => f.type === 'currency')
  const leadField = lead ? schema.fields[lead] : undefined
  const leadIsText = leadField && (TEXT.includes(leadField.type) || leadField.type === 'many_to_one')

  return {
    title: (leadIsText && shown.includes(lead) && text(lead)) || record.display,
    identifier: text(identifier),
    person: text(person),
    subtitle: text(subtitle),
    chips: rest
      .filter((name) => schema.fields[name].type === 'selection' && schema.fields[name].tones)
      .map((name) => {
        const field = schema.fields[name]
        const value = String(record.values[name])
        return {
          name,
          label: field.choices?.find((choice) => String(choice.value) === value)?.label ?? value,
          tone: field.tones?.[value] ?? ('neutral' as Tone),
        }
      })
      // A neutral state is nothing to act on: on a card, silence says it, and the ones that matter stand out.
      .filter((chip) => chip.tone !== 'neutral'),
    date: date ? { label: schema.fields[date].label, text: formatDate(String(record.values[date])) } : null,
    countLabel: count ? schema.fields[count].label : null,
    count: count ? counted(Number(record.values[count]), schema.fields[count].label.toLowerCase()) : null,
    amount: amount
      ? {
          label: schema.fields[amount].label,
          short: formatMoneyCompact(String(record.values[amount])),
          exact: formatMoney(String(record.values[amount])),
        }
      : null,
  }
}
