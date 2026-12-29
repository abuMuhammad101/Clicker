import { Plus } from 'lucide-react'
import type { ReactNode } from 'react'
import { isNumericType, renderListCell } from '@/fields/listRegistry'
import { ListCell } from '@/fields/shared/ListCell'
import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import type { RecordEnvelope } from '@/types/record'

export interface PreviewList {
  key: string
  label: string
  icon: string | null
  count?: number
  /** The one the question is about. */
  at?: boolean
}

/** What the open page shows: always something the owner has just answered. */
export type PreviewPage =
  | { kind: 'empty' }
  | { kind: 'home'; title: string; add: string | null; steps: string[] }
  | { kind: 'records'; step: GuideStep; live: Live | null; records: RecordEnvelope[] }
  | { kind: 'built'; title: string; steps: (GuideStep & { names: string[] })[] }

/** More places than this and the table keeps to the ones nearest the place being counted. */
const PLACES_SHOWN = 4
const ROWS_SHOWN = 9

/**
 * The owner's own Clicker, beside the question that is building it. A list
 * joins the sidebar when they are asked about it, never before, and the open
 * page fills with what they type: grey while it is being typed, solid once it
 * is saved. Whatever isn't known yet is a plain bar, never an invented value.
 * It is a picture of the answers, so it is inert and hidden from screen
 * readers, who hear the same things from the form.
 */
export function CompanyPreview({ company, lists, page }: { company: string; lists: PreviewList[]; page: PreviewPage }) {
  return (
    <div className="setup-preview" aria-hidden inert>
      <div className="setup-preview__side">
        <div className="setup-preview__company">
          <span className="setup-preview__mark">{company.slice(0, 1).toUpperCase()}</span>
          {company ? <span className="setup-preview__name">{company}</span> : <Bar width={88} />}
        </div>
        {lists.map((list) => (
          <div key={list.key} className={cn('setup-preview__list', list.at && 'setup-preview__list--at')}>
            <ModelIcon name={list.icon} />
            <span>{list.label}</span>
            {Boolean(list.count) && <span className="setup-preview__count">{list.count}</span>}
          </div>
        ))}
        {/* What is still to come, without naming it. */}
        {[72, 96, 60].slice(0, Math.max(0, 3 - lists.length)).map((width) => (
          <div key={width} className="setup-preview__list">
            <Bar width={14} />
            <Bar width={width} />
          </div>
        ))}
      </div>
      <div className="setup-preview__page">
        <Page page={page} />
      </div>
    </div>
  )
}

function Page({ page }: { page: PreviewPage }) {
  if (page.kind === 'empty') {
    return (
      <>
        <Head title={<Bar width={120} tall />} />
        <Waiting />
      </>
    )
  }
  if (page.kind === 'home') {
    return (
      <>
        <Head title={page.title} add={page.add} />
        {page.steps.length ? (
          <ol className="setup-preview__steps">
            {page.steps.map((name, i) => (
              <li key={i}>
                <span>{i + 1}</span>
                {name}
              </li>
            ))}
          </ol>
        ) : (
          <Waiting />
        )}
      </>
    )
  }
  if (page.kind === 'built') {
    return (
      <>
        <Head title={page.title} />
        <ul className="setup-preview__built">
          {page.steps.map((step) => (
            <li key={step.route}>
              <strong>{step.count}</strong>
              <span>{step.count === 1 ? step.noun : step.nouns.toLowerCase()}</span>
              <span className="setup-preview__names">{step.names.join(', ')}</span>
            </li>
          ))}
        </ul>
      </>
    )
  }
  return (
    <>
      <Head title={page.step.nouns} />
      {!page.live ? <Waiting /> : page.step.each ? <Counted {...page} live={page.live} /> : <Records {...page} live={page.live} />}
    </>
  )
}

function Head({ title, add }: { title: ReactNode; add?: string | null }) {
  return (
    <div className="setup-preview__head">
      <span className="setup-preview__title">{title}</span>
      {add && (
        <span className="setup-preview__add">
          <Plus />
          {add}
        </span>
      )}
    </div>
  )
}

/** The records added so far, newest first, under the one being typed. */
function Records({ live, records }: { live: Live; records: RecordEnvelope[] }) {
  const { schema, names, values } = live
  const typing = values[names[0]] != null && values[names[0]] !== ''
  if (!typing && !records.length) return <Waiting heads={names.map((name) => schema.fields[name].label)} />
  const cell = (name: string, value: unknown, label: string | null) =>
    renderListCell({ schema: { ...schema.fields[name], target: undefined }, value, label })
  return (
    <table className="setup-preview__table">
      <thead>
        <tr>
          {names.map((name) => (
            <th key={name} className={cn(isNumericType(schema.fields[name].type) && 'setup-preview__number')}>
              {schema.fields[name].label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {typing && (
          <tr className="setup-preview__typing">
            {names.map((name) => {
              // A picked record's name is known once it is saved; until then the cell waits.
              const known = values[name] != null && values[name] !== '' && schema.fields[name].type !== 'many_to_one'
              return <td key={name}>{known && cell(name, values[name], null)}</td>
            })}
          </tr>
        )}
        {records.slice(0, ROWS_SHOWN).map((record) => (
          <tr key={record.id} className="setup-preview__saved">
            {names.map((name) => (
              <td key={name}>{cell(name, record.values[name], record.labels[name] ?? null)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** One number for each thing in each place: the whole picture, while the form asks one place at a time. */
function Counted({ step, live }: { step: GuideStep; live: Live }) {
  const field = live.schema.fields[live.names[0]]
  const all = step.per?.rows ?? []
  const from = Math.max(0, Math.min(all.findIndex((p) => p.id === live.place) - 1, all.length - PLACES_SHOWN))
  const places = all.length ? all.slice(from, from + PLACES_SHOWN) : [{ id: null, display: field.label }]
  const rows = step.each!.rows
  if (!rows.length) return <Waiting />
  return (
    <table className="setup-preview__table">
      <thead>
        <tr>
          <th>{live.schema.fields[step.each!.field]?.label}</th>
          {places.map((place) => (
            <th key={place.id} className={cn('setup-preview__number', place.id === live.place && all.length > 1 && 'setup-preview__here')}>
              {place.display}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.slice(0, ROWS_SHOWN).map((row) => (
          <tr key={row.id}>
            <td>
              <ListCell>
                <span className="list-cell__text">{row.display}</span>
              </ListCell>
            </td>
            {places.map((place) => {
              const value = live.values[`${place.id ?? ''}:${row.id}`]
              return (
                <td key={place.id}>
                  {/* As they typed it: "40", not the "40.000" a stored count is padded to. */}
                  <ListCell empty={value == null || value === ''} className="list-cell--numeric">
                    {String(value)}
                  </ListCell>
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Nothing known yet: still bars where rows will be. */
function Waiting({ heads }: { heads?: string[] }) {
  return (
    <div className="setup-preview__waiting">
      {heads && (
        <div className="setup-preview__heads">
          {heads.map((head) => (
            <span key={head}>{head}</span>
          ))}
        </div>
      )}
      {[168, 132, 152, 116, 144].map((width) => (
        <div key={width}>
          <Bar width={width} />
          <Bar width={56} />
        </div>
      ))}
    </div>
  )
}

function Bar({ width, tall }: { width: number; tall?: boolean }) {
  return <span className={cn('setup-preview__bar', tall && 'setup-preview__bar--tall')} style={{ width }} />
}
