import { useState, type CSSProperties, type ReactNode } from 'react'
import { ArrowRight, Check, Undo2 } from 'lucide-react'
import { FigureNumber } from '@/components/FigureNumber'
import { StatusChip } from '@/components/StatusChip'
import { Button } from '@/components/ui/button'
import { formatDate, formatDateTime } from '@/lib/dates'
import { Link } from '@/lib/Link'
import { formatDecimal, formatMoney } from '@/lib/money'
import { RecordRef } from '@/records'
import { settle, useSession } from './session'
import type {
  AttentionBlock, Block, BreakdownBlock, Cell, ChoicesBlock, Effect, FigureBlock, HelpBlock, HistoryBlock, PlanBlock, RecordBlock, RecordsBlock, ShownChange,
} from './types'

/**
 * Command's answers, drawn. Each block is the same for every module: what is in it comes labelled and typed from the
 * server, so nothing here knows what a job or a bill is.
 */
export function BlockView({ block, onSay }: { block: Block; onSay: (text: string) => void }) {
  switch (block.type) {
    case 'plan':
      return <Plan plan={block} />
    case 'figure':
      return <Figure block={block} />
    case 'records':
      return <Records block={block} />
    case 'breakdown':
      return <Breakdown block={block} />
    case 'record':
      return <OneRecord block={block} />
    case 'choices':
      return <Choices block={block} onSay={onSay} />
    case 'attention':
      return <Attention block={block} onSay={onSay} />
    case 'history':
      return <History block={block} />
    case 'help':
      return <Help block={block} onSay={onSay} />
  }
}

/** A value by its type; whole amounts drop their empty paisa, since a sentence or a short row is not a ledger. */
export function shownValue(type: string, value: unknown, label?: string | null): string {
  if (value === null || value === undefined || value === '') return '—'
  switch (type) {
    case 'currency':
      return formatMoney(String(value)).replace(/\.00$/, '')
    case 'integer':
      return formatDecimal(String(value), 0)
    case 'decimal':
      return String(value).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
    case 'date':
      return formatDate(String(value))
    case 'datetime':
      return formatDateTime(String(value))
    case 'boolean':
      return typeof value === 'string' ? value : value ? 'Yes' : 'No'
    default:
      return label ?? String(value)
  }
}

function More({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="cmd-more">
      {children}
      <ArrowRight aria-hidden />
    </Link>
  )
}

function Figure({ block }: { block: FigureBlock }) {
  return (
    <div className="cmd-figure">
      <p className="cmd-figure__value" title={block.help ?? undefined}><FigureNumber text={shownValue(block.kind, block.value)} /></p>
      {block.before && (
        <p className="cmd-figure__before">
          <Link to={block.before.link}>{block.before.label}: {shownValue(block.kind, block.before.value)}</Link>
        </p>
      )}
      <More to={block.link}>Open the list</More>
    </div>
  )
}

function CellView({ cell }: { cell: Cell }) {
  if (cell.tone && cell.label) return <StatusChip label={cell.label} tone={cell.tone} />
  const text = shownValue(cell.type, cell.value, cell.label)
  return <span title={`${cell.label_of}: ${text}`}>{text}</span>
}

/**
 * The columns a short list has room for: at most three, nearest the end (the amount and the state sit last), leaving
 * out any that is empty all the way down or a state that every row shares, which says nothing about a row.
 */
export function shownColumns(rows: RecordsBlock['rows']): number[] {
  return (rows[0]?.cells ?? [])
    .map((_, index) => index)
    .filter((index) => {
      const cells = rows.map((row) => row.cells[index])
      if (cells.every((cell) => cell.value === null || cell.value === '')) return false
      if (rows.length > 1 && cells[0].tone && cells.every((cell) => cell.value === cells[0].value)) return false
      return !rows.every((row, at) => cells[at].label && row.display.includes(cells[at].label!))
    })
    .slice(-3)
}

function Records({ block }: { block: RecordsBlock }) {
  const columns = shownColumns(block.rows)
  const more = block.total - block.rows.length
  return (
    <div className="cmd-records">
      <ul className="cmd-rows cmd-rows--table" style={{ '--columns': Math.max(columns.length, 1) } as CSSProperties}>
        {block.rows.map((row) => (
          <li key={row.id}>
            <RecordRef model={block.model} id={row.id} surface="peek" className="cmd-row">
              <span className="cmd-row__name">{row.display}</span>
              {columns.map((index) => row.cells[index]).map((cell) => (
                <span key={cell.field} className={`cmd-row__cell cmd-row__cell--${cell.type}`}><CellView cell={cell} /></span>
              ))}
            </RecordRef>
          </li>
        ))}
      </ul>
      <More to={block.link}>{more > 0 ? `Open all ${block.total} in the list` : 'Open in the list'}</More>
    </div>
  )
}

function Breakdown({ block }: { block: BreakdownBlock }) {
  const [all, setAll] = useState(false)
  const filled = block.bars.filter((bar) => Number(bar.value) !== 0)
  const shown = all ? filled : filled.slice(0, 10)
  const top = Math.max(...filled.map((bar) => Math.abs(Number(bar.value))), 1)
  return (
    <div className="cmd-breakdown">
      <ul className="cmd-bars" aria-label={block.label}>
        {shown.map((bar) => {
          const inside = (
            <>
              <span className="cmd-bar__label" title={bar.label}>{bar.label}</span>
              <span className="cmd-bar__track" aria-hidden><span style={{ width: `${(Math.abs(Number(bar.value)) / top) * 100}%` }} /></span>
              <span className="cmd-bar__value">{shownValue(block.kind, bar.value)}</span>
            </>
          )
          return <li key={bar.label}>{bar.link ? <Link to={bar.link} className="cmd-bar">{inside}</Link> : <span className="cmd-bar">{inside}</span>}</li>
        })}
      </ul>
      {!all && filled.length > shown.length && (
        <button type="button" className="cmd-more" onClick={() => setAll(true)}>Show {filled.length - shown.length} more</button>
      )}
      <More to={block.link}>Open the list</More>
    </div>
  )
}

function OneRecord({ block }: { block: RecordBlock }) {
  return (
    <div className="cmd-record">
      <div className="cmd-record__head">
        <RecordRef model={block.model} id={block.id} surface="peek" className="cmd-record__name">{block.display}</RecordRef>
        {block.state?.label && <StatusChip label={block.state.label} tone={block.state.tone ?? 'neutral'} />}
      </div>
      <dl className="cmd-facts">
        {[...block.figures.map((f) => ({ key: f.label, label: f.label, text: shownValue(f.kind, f.value) })),
          ...block.facts.filter((f) => !(f.label && block.display.includes(f.label))).map((f) => ({ key: f.field, label: f.label_of, text: shownValue(f.type, f.value, f.label) }))]
          .slice(0, 6)
          .map((fact) => (
            <div key={fact.key}>
              <dt>{fact.label}</dt>
              <dd title={fact.text}>{fact.text}</dd>
            </div>
          ))}
      </dl>
    </div>
  )
}

function Choices({ block, onSay }: { block: ChoicesBlock; onSay: (text: string) => void }) {
  const { saying, settling } = useSession()
  return (
    <ul className="cmd-choices">
      {block.choices.map((choice) => (
        <li key={`${choice.label} ${choice.say}`}>
          <button type="button" disabled={saying != null || settling != null} onClick={() => onSay(choice.say)}>{choice.label}</button>
        </li>
      ))}
    </ul>
  )
}

function Attention({ block, onSay }: { block: AttentionBlock; onSay: (text: string) => void }) {
  return (
    <div className="cmd-attention">
      {block.alerts.length > 0 && (
        <dl className="cmd-alerts">
          {block.alerts.map((alert) => (
            <div key={`${alert.label} ${alert.link}`}>
              <dt>{alert.label}</dt>
              <dd><Link to={alert.link}><FigureNumber text={shownValue(alert.kind, alert.value)} /></Link></dd>
            </div>
          ))}
        </dl>
      )}
      <ul className="cmd-rows">
        {block.tasks.map((task) => (
          <li key={`${task.label} ${task.kinds}`} className="cmd-task">
            <span className="cmd-task__count">{task.count}</span>
            <span className="cmd-task__what">
              <span className="cmd-task__label">{task.label} <span>{task.kinds}</span></span>
              <span className="cmd-task__records">
                {task.records.map((record, index) => (
                  <span key={record.id}>{index > 0 && ', '}<RecordRef model={task.model} id={record.id} surface="peek">{record.display.split(' · ')[0]}</RecordRef></span>
                ))}
                {task.count > task.records.length && ` and ${task.count - task.records.length} more`}
              </span>
            </span>
            {task.say && <button type="button" className="cmd-task__do" onClick={() => onSay(task.say!)}>Prepare</button>}
          </li>
        ))}
      </ul>
    </div>
  )
}

function History({ block }: { block: HistoryBlock }) {
  return (
    <div>
      <ol className="cmd-history">
        {block.entries.map((entry) => (
          <li key={entry.id}>
            <span className="cmd-history__at">{formatDateTime(entry.at)}</span>
            <span className="cmd-history__what">
              <strong>{entry.who}</strong>{' '}
              {entry.action === 'create' ? 'created it' : entry.changes.length === 0 ? 'updated it' : entry.changes.map((change, index) => (
                <span key={change.field}>{index > 0 && ', '}<ChangeText change={change} /></span>
              ))}
            </span>
          </li>
        ))}
      </ol>
      {block.more > 0 && (
        <RecordRef model={block.model} id={block.id} className="cmd-more">{block.more} earlier, on the record<ArrowRight aria-hidden /></RecordRef>
      )}
    </div>
  )
}

function Help({ block, onSay }: { block: HelpBlock; onSay: (text: string) => void }) {
  return (
    <div className="cmd-help">
      {block.sections.map((section) => (
        <section key={section.title}>
          <h3>{section.title}</h3>
          <p>{section.text}</p>
          {section.examples.map((example) => <button key={example} type="button" onClick={() => onSay(example)}>{example}</button>)}
        </section>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- the plan

function ChangeText({ change, made = false }: { change: ShownChange; made?: boolean }) {
  const after = shownValue(change.type, change.after)
  if (made || change.before === null || change.before === '') return <>{change.label} {after === '—' ? 'cleared' : after}</>
  return (
    <>
      {!change.after_tone && `${change.label} `}
      {[change.before, ...(change.via ?? []), change.after].map((value, index) => (
        <span key={index} className={index > (change.via?.length ?? 0) ? 'cmd-change__after' : 'cmd-change__before'}>
          {index > 0 && <span className="cmd-change__arrow" aria-label="to">→</span>}
          {shownValue(change.type, value)}
        </span>
      ))}
    </>
  )
}

const PEEK = 5

const STATUS: Partial<Record<PlanBlock['status'], string>> = {
  done: 'Done', dismissed: 'Cancelled', undone: 'Undone', replaced: 'Out of date',
}

/**
 * What would change, before it does: every record, from what to what, and anything that follows from it. This is a
 * rehearsal's result, not a description, which is why confirming it can't do anything else.
 */
function Plan({ plan }: { plan: PlanBlock }) {
  const { settling, saying } = useSession()
  const [all, setAll] = useState(false)
  const busy = settling === plan.id
  const open = plan.status === 'proposed'
  const mains = plan.effects.filter((effect) => effect.main)
  const follows = plan.effects.filter((effect) => !effect.main && !effect.minor && !effect.unseen)
  const minor = new Map<string, Effect[]>()
  for (const effect of plan.effects) if (effect.minor) minor.set(effect.kinds ?? '', [...(minor.get(effect.kinds ?? '') ?? []), effect])
  const unseen = plan.effects.reduce((sum, effect) => sum + (effect.unseen ?? 0), 0)
  const shown = all ? mains : mains.slice(0, PEEK)
  return (
    <section className="cmd-plan" data-status={plan.status} aria-label={plan.title}>
      <header className="cmd-plan__head">
        <h3>{plan.title}</h3>
        {STATUS[plan.status] && (
          <span className="cmd-plan__status">{plan.status === 'done' && <Check aria-hidden />}{STATUS[plan.status]}</span>
        )}
      </header>
      <ul className="cmd-plan__effects">
        {shown.map((effect, index) => <EffectRow key={index} effect={effect} single={mains.length === 1} />)}
      </ul>
      {mains.length > shown.length && (
        <button type="button" className="cmd-more" onClick={() => setAll(true)}>Show {mains.length - shown.length} more</button>
      )}
      {(follows.length > 0 || minor.size > 0 || unseen > 0) && (
        <div className="cmd-plan__also">
          <h4>This also</h4>
          <ul className="cmd-plan__effects">
            {follows.map((effect, index) => <EffectRow key={index} effect={effect} />)}
            {[...minor].map(([kinds, group]) => (
              <li key={kinds} className="cmd-effect cmd-effect--quiet">{group.length === 1 ? `1 ${group[0].kind}` : `${group.length} ${kinds}`}</li>
            ))}
            {unseen > 0 && <li className="cmd-effect cmd-effect--quiet">{unseen} {unseen === 1 ? 'record' : 'records'} your role can’t open</li>}
          </ul>
        </div>
      )}
      {plan.left_out.length > 0 && (
        <div className="cmd-plan__also">
          <h4>Left out</h4>
          {plan.left_out.map((group) => (
            <p key={group.reason} className="cmd-plan__left">
              <strong>{group.records.join(', ')}{group.count > group.records.length && ` and ${group.count - group.records.length} more`}</strong> {group.reason}
            </p>
          ))}
        </div>
      )}
      {open && plan.notes.map((note) => <p key={note} className="cmd-plan__note">{note}</p>)}
      {open && (
        <footer className="cmd-plan__foot">
          <Button className="h-[var(--control-height)]" disabled={busy || saying != null} onClick={() => void settle(plan.id, 'confirm')}>
            {busy ? 'Working…' : 'Confirm'}
          </Button>
          <Button variant="ghost" className="h-[var(--control-height)]" disabled={busy || saying != null} onClick={() => void settle(plan.id, 'dismiss')}>Cancel</Button>
        </footer>
      )}
      {plan.can_undo && (
        <button type="button" className="cmd-more" disabled={busy || saying != null} onClick={() => void settle(plan.id, 'undo')}>
          <Undo2 aria-hidden /> Undo
        </button>
      )}
    </section>
  )
}

function EffectRow({ effect, single = false }: { effect: Effect; single?: boolean }) {
  const changes = effect.changes ?? []
  // The plan's title already names the one record it is about.
  const name = single ? null : effect.id && effect.model
    ? <RecordRef model={effect.model} id={effect.id} surface="peek" className="cmd-effect__name">{effect.display}</RecordRef>
    : <span className="cmd-effect__name">{effect.display}</span>
  if (effect.made) {
    // Something new: what it will hold. All of it when it was asked for; the gist, without its zeros, when it follows.
    const told = effect.main ? changes : changes.filter((c) => c.type !== 'longtext' && Number(c.after) !== 0).slice(0, 6)
    return (
      <li className="cmd-effect cmd-effect--made">
        {name}
        <dl className="cmd-facts">
          {told.map((change) => (
            <div key={change.field}><dt>{change.label}</dt><dd>{shownValue(change.type, change.after)}</dd></div>
          ))}
        </dl>
      </li>
    )
  }
  return (
    <li className="cmd-effect" data-single={single || undefined}>
      {name}
      <span className="cmd-effect__changes">
        {changes.map((change) => <span key={change.field}><ChangeText change={change} /></span>)}
        {!!effect.more_changes && <span>and {effect.more_changes} more</span>}
      </span>
    </li>
  )
}
