import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Check, Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { renderFormField } from '@/fields/registry'
import { ApiError, apiSend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { useModelSchema } from '@/lib/useModelSchema'
import type { RecordEnvelope } from '@/types/record'
import type { FieldSchema, ModelSchema } from '@/types/schema'
import type { GuideStep } from './guide'
import './guide.css'

type Values = Record<string, unknown>
/** A field as setup asks for it: a new record's rules, and no help text (the question is the help). */
const asked = (field: FieldSchema): FieldSchema => ({
  ...field,
  read_only: field.read_only_on_create ?? field.read_only,
  help_text: undefined,
  required: false,
})
/** What the form holds right now, for a container that shows it taking shape. */
export interface Live {
  route: string
  schema: ModelSchema
  /** The fields being asked for, in order. */
  names: string[]
  /** By field name; or, when counting, by `place:row`. */
  values: Values
  place?: number | null
}

const empty = (value: unknown) => value == null || value === ''

/**
 * One setup question answered with real records: the few fields its model
 * says are enough, saved through the same API as any form, so what an owner
 * adds here is already in their company. Everything is drawn by the field
 * registry; nothing here knows what is being added.
 */
export function QuickAdd({
  step,
  onAdded,
  onLive,
  onNext,
}: {
  step: GuideStep
  onAdded: Props['onAdded']
  onLive?: Props['onLive']
  onNext: () => void
}) {
  const state = useModelSchema(step.app_label, step.model)
  if (state.status === 'loading') return <div className="quick-add__wait" aria-busy="true" />
  if (state.status === 'error') {
    return (
      <>
        <p className="setup__error">{state.message}</p>
        <Button variant="outline" onClick={onNext}>
          Continue
        </Button>
      </>
    )
  }
  const props = { step, schema: state.schema, onAdded, onLive, onNext }
  return step.each ? <FillDown {...props} /> : <OneByOne {...props} />
}

interface Props {
  step: GuideStep
  schema: ModelSchema
  onAdded: (step: GuideStep, record: RecordEnvelope) => void
  /** Told on every change. Must keep its identity between renders. */
  onLive?: (live: Live) => void
  onNext: () => void
}

function OneByOne({ step, schema, onAdded, onLive, onNext }: Props) {
  // The fields named, plus any the record can't be saved without.
  const names = useMemo(() => {
    const needed = Object.entries(schema.fields)
      .filter(([name, f]) => f.required && f.default == null && !f.read_only_on_create && !(name in step.preset))
      .map(([name]) => name)
    return [...new Set([...step.quick, ...needed])].filter((name) => schema.fields[name])
  }, [schema, step])
  const starting = useMemo<Values>(
    () => Object.fromEntries(names.map((name) => [name, schema.fields[name].default ?? null])),
    [names, schema],
  )
  const [values, setValues] = useState<Values>(starting)
  const [errors, setErrors] = useState<Record<string, string[]>>({})
  const [saving, setSaving] = useState(false)
  const form = useRef<HTMLFormElement>(null)
  const lead = names[0]
  const typed = !empty(values[lead])

  const focusLead = () => form.current?.querySelector<HTMLElement>('input, button[role="combobox"]')?.focus()
  useEffect(focusLead, [])
  useEffect(() => onLive?.({ route: step.route, schema, names, values }), [onLive, step.route, schema, names, values])

  async function add() {
    setSaving(true)
    setErrors({})
    try {
      const filled = Object.fromEntries(Object.entries(values).filter(([, value]) => !empty(value)))
      const saved = await apiSend<RecordEnvelope>('POST', `/data/${step.app_label}/${step.model}/`, { ...step.preset, ...filled })
      onAdded(step, saved)
      // What was picked stays picked (the same unit, the same branch); what was typed is new each time.
      setValues((current) =>
        Object.fromEntries(
          names.map((name) => [name, ['selection', 'many_to_one'].includes(schema.fields[name].type) ? current[name] : starting[name]]),
        ),
      )
      focusLead()
      return true
    } catch (error) {
      if (error instanceof ApiError && error.validation) setErrors(error.validation)
      else setErrors({ form: [error instanceof Error ? error.message : 'That didn’t save. Try again.'] })
      return false
    } finally {
      setSaving(false)
    }
  }

  const other = Object.entries(errors).find(([name]) => !names.includes(name))
  return (
    <form
      ref={form}
      className="quick-add"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        if (typed && !saving) void add()
      }}
    >
      <div className="quick-add__fields">
        {names.map((name) => (
          <div key={name} className={cn('quick-add__field', name === lead && 'quick-add__field--lead')}>
            {renderFormField({
              name,
              schema: asked(schema.fields[name]),
              value: values[name],
              displayValue: null,
              error: errors[name]?.[0],
              onChange: (value) => setValues((current) => ({ ...current, [name]: value })),
            })}
          </div>
        ))}
        <Button type="submit" variant="outline" disabled={!typed || saving} className="quick-add__add">
          <Plus aria-hidden />
          Add
        </Button>
      </div>
      {other && <p className="setup__error">{other[1][0]}</p>}
      <Added step={step} />
      <Foot
        added={step.count > 0 || typed}
        busy={saving}
        // Something typed and not yet added is added, never lost.
        onNext={async () => {
          if (!typed || (await add())) onNext()
        }}
      />
    </form>
  )
}

/** One row per record already there: type down the list, each number saved as its own record. */
function FillDown({ step, schema, onAdded, onLive, onNext }: Props) {
  const field = step.quick[0]
  const places = step.per?.rows ?? []
  const [place, setPlace] = useState<number | null>(places[0]?.id ?? null)
  const [typed, setTyped] = useState<Record<string, unknown>>({})
  const [saved, setSaved] = useState<Record<string, unknown>>({})
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [saving, setSaving] = useState(false)
  const rows = step.each!.rows
  // A place taken back off the list while counting: count somewhere that is still there.
  if (place != null && !places.some((p) => p.id === place)) setPlace(places[0]?.id ?? null)
  const at = (row: number, where = place) => `${where ?? ''}:${row}`

  useEffect(
    () => onLive?.({ route: step.route, schema, names: [field], values: { ...typed, ...saved }, place }),
    [onLive, step.route, schema, field, typed, saved, place],
  )

  /** Everything typed anywhere and not yet saved. True when it all went in. */
  async function save() {
    setSaving(true)
    let clean = true
    for (const [key, value] of Object.entries(typed)) {
      if (empty(value) || key in saved) continue
      const [where, row] = key.split(':')
      // What was taken back off the list since it was typed is not counted.
      if (!rows.some((r) => r.id === Number(row)) || (where && !places.some((p) => p.id === Number(where)))) continue
      try {
        const record = await apiSend<RecordEnvelope>('POST', `/data/${step.app_label}/${step.model}/`, {
          ...step.preset,
          [step.each!.field]: Number(row),
          [field]: value,
          ...(where && step.per ? { [step.per.field]: Number(where) } : {}),
        })
        setSaved((all) => ({ ...all, [key]: value }))
        setErrors((all) => Object.fromEntries(Object.entries(all).filter(([other]) => other !== key)))
        onAdded(step, record)
      } catch (error) {
        clean = false
        const why = error instanceof ApiError && error.validation ? Object.values(error.validation)[0][0] : (error as Error).message
        setErrors((all) => ({ ...all, [key]: why }))
      }
    }
    setSaving(false)
    return clean
  }

  if (!rows.length) {
    return (
      <div className="quick-add">
        <p className="setup__lead">There’s nothing to count yet. It will be waiting on your home page.</p>
        <Foot added busy={false} onNext={onNext} />
      </div>
    )
  }
  return (
    <form
      className="quick-add"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        void save()
      }}
    >
      {places.length > 1 && (
        <fieldset className="setup__chips quick-add__places" aria-label="Where">
          {places.map((option) => (
            <label key={option.id} className={cn('setup-chip', place === option.id && 'setup-chip--on')}>
              <input type="radio" name="place" className="setup__radio" checked={place === option.id} onChange={() => setPlace(option.id)} />
              {option.display}
            </label>
          ))}
        </fieldset>
      )}
      <ul className="fill-down" key={place}>
        {rows.map((row) => {
          const key = at(row.id)
          return (
            <li key={row.id} className="fill-down__row" role="group" aria-label={`${row.display}, ${row.hint}`}>
              <span className="fill-down__name">{row.display}</span>
              {key in saved ? (
                <span className="fill-down__saved">
                  <Check aria-hidden /> {String(saved[key])}
                </span>
              ) : (
                <div className="fill-down__field">
                  {renderFormField({
                    name: `${field}-${key}`,
                    schema: asked(schema.fields[field]),
                    value: typed[key] ?? null,
                    displayValue: null,
                    error: errors[key],
                    onChange: (value) => setTyped((all) => ({ ...all, [key]: value })),
                  })}
                </div>
              )}
              <span className="fill-down__hint">{row.hint}</span>
            </li>
          )
        })}
      </ul>
      <Foot
        added={step.count > 0 || Object.values(typed).some((value) => !empty(value))}
        busy={saving}
        onNext={async () => {
          if (await save()) onNext()
        }}
      />
    </form>
  )
}

function Added({ step }: { step: GuideStep }) {
  if (!step.named.length) return null
  return (
    <ul className="quick-add__added" aria-live="polite" aria-label="Added">
      {step.named.map((name, i) => (
        <li key={`${name}-${step.count - i}`}>
          <Check aria-hidden />
          {name}
        </li>
      ))}
      {step.count > step.named.length && <li>+{step.count - step.named.length}</li>}
    </ul>
  )
}

function Foot({ added, busy, onNext }: { added: boolean; busy: boolean; onNext: () => void }) {
  return (
    <div className="setup__foot">
      <Button type="button" variant={added ? 'default' : 'ghost'} className="setup__go" disabled={busy} onClick={onNext}>
        {added ? 'Continue' : 'Skip for now'}
        <ArrowRight aria-hidden />
      </Button>
    </div>
  )
}
