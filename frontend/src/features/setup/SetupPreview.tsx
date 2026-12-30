import { useState } from 'react'
import { Check, Pencil, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { renderFormField } from '@/fields/registry'
import { Amount } from '@/fields/decimal/DecimalField'
import { ApiError, apiSend } from '@/lib/api'
import { organisation } from '@/lib/organisation'
import { cn } from '@/lib/utils'
import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import type { RecordEnvelope } from '@/types/record'
import { previewGrid, previewList, type PreviewRow } from './preview'

const initials = (name: string) =>
  name
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase())
    .join('')

function Money({ value }: { value: string }) {
  const { currency } = organisation()
  return <Amount value={value} places={currency.decimal_places} symbol={currency.symbol} />
}

/**
 * The page one setup step is making, as it fills: what has been added, to read,
 * fix or take back. Fixing is an ordinary edit and taking back is archiving, so
 * both are offered only where this person may write those fields.
 */
export function SetupPreview({
  company,
  step,
  live,
  records,
  typing,
  onChanged,
  onRemoved,
}: {
  company: string
  step: GuideStep
  live: Live | undefined
  records: RecordEnvelope[]
  /** This step's question is on screen, so what is being typed shows too. */
  typing: boolean
  onChanged: (step: GuideStep, record: RecordEnvelope) => void
  onRemoved: (step: GuideStep, record: RecordEnvelope, restored?: boolean) => void
}) {
  return (
    <section className={cn('sheet', step.each && 'sheet--grid')} aria-label={`${company}: ${step.tab}`}>
      <header className="sheet__head">
        <span className="sheet__company">{company}</span>
        <span className="sheet__kind">{step.tab}</span>
      </header>
      {step.each ? (
        <Shelves step={step} live={live} />
      ) : (
        <List step={step} live={live} records={records} typing={typing} onChanged={onChanged} onRemoved={onRemoved} />
      )}
    </section>
  )
}

function Empty({ children }: { children: string }) {
  return (
    <div className="sheet__empty">
      <i /> <i /> <i />
      <p>{children}</p>
    </div>
  )
}

function Shelves({ step, live }: { step: GuideStep; live: Live | undefined }) {
  const grid = previewGrid(step, live)
  if (!grid.rows.length) return <Empty>What you add to sell is counted here.</Empty>
  const many = grid.places.length > 1
  return (
    <div className="sheet__scroll">
      <table className="sheet__grid">
        <thead>
          <tr>
            <th scope="col">
              <span className="sr-only">Item</span>
            </th>
            {grid.places.map((place) => (
              <th key={place.id ?? 'one'} scope="col" className={cn(grid.at === place.id && 'sheet__at')}>
                {place.name}
              </th>
            ))}
            {many && <th scope="col">Total</th>}
          </tr>
        </thead>
        <tbody>
          {grid.rows.map((row) => (
            <tr key={row.id}>
              <th scope="row">
                {row.name}
                <small>{row.unit}</small>
              </th>
              {row.cells.map((cell, i) => (
                <td key={grid.places[i].id ?? 'one'} className={cn(cell == null && 'sheet__none')}>
                  {cell ?? '—'}
                </td>
              ))}
              {many && <td className={cn('sheet__total', row.total == null && 'sheet__none')}>{row.total ?? '—'}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function List({
  step,
  live,
  records,
  typing,
  onChanged,
  onRemoved,
}: {
  step: GuideStep
  live: Live | undefined
  records: RecordEnvelope[]
  typing: boolean
  onChanged: (step: GuideStep, record: RecordEnvelope) => void
  onRemoved: (step: GuideStep, record: RecordEnvelope, restored?: boolean) => void
}) {
  const [editing, setEditing] = useState<number | null>(null)
  const [gone, setGone] = useState<RecordEnvelope | null>(null)
  const [error, setError] = useState('')
  if (!live) return <div className="sheet__empty" aria-busy="true" />

  const groups = previewList(step, live, records, typing)
  const archive = live.schema.archive_field
  const may = (field: string) => !live.schema.fields[field]?.read_only
  const removable = Boolean(archive && may(archive))
  const editable = live.names.some(may)
  const person = step.bill?.part === 'by' || step.bill?.part === 'for'
  const url = (record: RecordEnvelope) => `/data/${step.app_label}/${step.model}/${record.id}/`

  async function archived(record: RecordEnvelope, restore: boolean) {
    setError('')
    try {
      const saved = await apiSend<RecordEnvelope>('PATCH', url(record), { [archive!]: restore })
      setGone(restore ? null : saved)
      onRemoved(step, saved, restore)
    } catch (failure) {
      const why = failure instanceof ApiError && failure.validation ? Object.values(failure.validation)[0][0] : null
      setError(why ?? (failure as Error).message)
    }
  }

  const count = records.length
  if (!groups.length && !gone) return <Empty>What you add shows here as you go.</Empty>
  return (
    <>
      <div className="sheet__scroll">
        {groups.map((group) => (
          <div key={group.title ?? ''}>
            {group.title && <h2 className="sheet__group">{group.title}</h2>}
            <ul className="sheet__rows">
              {group.rows.map((row) =>
                row.record && editing === row.id ? (
                  <Editor
                    key={row.id}
                    step={step}
                    live={live}
                    record={row.record}
                    onDone={(saved) => {
                      if (saved) onChanged(step, saved)
                      setEditing(null)
                    }}
                  />
                ) : (
                  <Row key={row.id} row={row} person={person}>
                    {row.record && (editable || removable) && (
                      <span className="sheet__actions">
                        {editable && (
                          <button type="button" aria-label={`Edit ${row.name}`} onClick={() => setEditing(row.record!.id)}>
                            <Pencil aria-hidden />
                          </button>
                        )}
                        {removable && (
                          <button type="button" aria-label={`Remove ${row.name}`} onClick={() => void archived(row.record!, false)}>
                            <X aria-hidden />
                          </button>
                        )}
                      </span>
                    )}
                  </Row>
                ),
              )}
            </ul>
          </div>
        ))}
      </div>
      <footer className="sheet__foot" aria-live="polite">
        {error ? (
          <span className="setup__error">{error}</span>
        ) : gone ? (
          <>
            Removed {gone.display}
            <button type="button" onClick={() => void archived(gone, true)}>
              Undo
            </button>
          </>
        ) : (
          count ? `${count} added` : 'Press Add to keep it'
        )}
      </footer>
    </>
  )
}

function Row({ row, person, children }: { row: PreviewRow; person: boolean; children?: React.ReactNode }) {
  return (
    <li className={cn('sheet__row', row.id === 'draft' && 'sheet__row--draft')}>
      {person && (
        <span className="sheet__avatar" aria-hidden>
          {initials(row.name)}
        </span>
      )}
      <span className="sheet__name">
        {row.name}
        {row.detail && <small>{row.detail}</small>}
      </span>
      {children}
      {row.price && (
        <span className="sheet__price">
          <Money value={row.price} />
        </span>
      )}
    </li>
  )
}

/** A row opened where it stands: the same few fields that were asked for. */
function Editor({
  step,
  live,
  record,
  onDone,
}: {
  step: GuideStep
  live: Live
  record: RecordEnvelope
  onDone: (saved?: RecordEnvelope) => void
}) {
  const names = live.names.filter((name) => !live.schema.fields[name].read_only)
  const [values, setValues] = useState<Record<string, unknown>>(() =>
    Object.fromEntries(names.map((name) => [name, record.values[name] ?? null])),
  )
  const [errors, setErrors] = useState<Record<string, string[]>>({})
  const [saving, setSaving] = useState(false)

  async function save(event: React.FormEvent) {
    event.preventDefault()
    setSaving(true)
    try {
      const changed = Object.fromEntries(names.filter((n) => values[n] !== (record.values[n] ?? null)).map((n) => [n, values[n]]))
      onDone(
        Object.keys(changed).length
          ? await apiSend<RecordEnvelope>('PATCH', `/data/${step.app_label}/${step.model}/${record.id}/`, changed)
          : undefined,
      )
    } catch (error) {
      setSaving(false)
      if (error instanceof ApiError && error.validation) setErrors(error.validation)
      else setErrors({ form: [(error as Error).message] })
    }
  }

  const other = Object.entries(errors).find(([name]) => !names.includes(name))
  return (
    <li className="sheet__edit">
      <form noValidate onSubmit={save} onKeyDown={(event) => event.key === 'Escape' && !event.defaultPrevented && onDone()}>
        {names.map((name) => (
          <div key={name}>
            {renderFormField({
              name: `edit-${name}`,
              schema: { ...live.schema.fields[name], help_text: undefined },
              value: values[name],
              displayValue: record.labels[name] ?? null,
              error: errors[name]?.[0],
              onChange: (value) => setValues((current) => ({ ...current, [name]: value })),
            })}
          </div>
        ))}
        {other && <p className="setup__error">{other[1][0]}</p>}
        <div className="sheet__edit-foot">
          <Button type="button" variant="ghost" onClick={() => onDone()}>
            Cancel
          </Button>
          <Button type="submit" disabled={saving}>
            <Check aria-hidden />
            Save
          </Button>
        </div>
      </form>
    </li>
  )
}
