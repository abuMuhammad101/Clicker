import { useEffect, useRef, useState } from 'react'
import { CalendarDays, CloudOff } from 'lucide-react'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { PersonMark } from '@/components/PersonMark'
import { StateGlyph, StatusChip } from '@/components/StatusChip'
import { stageProgress } from '@/components/stageProgress'
import { Skeleton } from '@/components/ui/skeleton'
import { aggregateDisplay } from '@/fields/aggregateDisplay'
import { apiGet, apiSend, ApiError } from '@/lib/api'
import type { GroupHeader } from '@/lib/listQuery'
import { toast } from '@/lib/toast'
import { cn } from '@/lib/utils'
import { emitRecordChanged, isRecordHeld, RecordRef, type ModelRef } from '@/records'
import type { RecordEnvelope } from '@/types/record'
import type { ModelSchema, WorkflowTransition } from '@/types/schema'
import { boardCard } from './boardCard'
import { errorMessage, type ListResponse } from './useRecordWindow'
import './BoardView.css'

/** Cards a column fetches at a time. A column is read from its top; the rest are one click away. */
const COLUMN_PAGE = 25

interface Move {
  record: RecordEnvelope
  transition: WorkflowTransition
  /** The consequence, in the record's own words when the schema has them. */
  question: string
}

/**
 * A grouped list as a board: a column per group, a card per record, from the same groups, filters, sort and
 * columns as the table. Grouped by the workflow's state, a card can be dragged to a column its record may move
 * to, which runs that transition (and nothing else: the state itself is never written). Only the steps the server
 * says this person may take on this record light up, and every move asks first, because none can be dragged back.
 * The same steps are buttons in the card's peek, so nothing here needs a pointer.
 */
export function BoardView({
  schema,
  modelRef,
  groups,
  groupBy,
  columns,
  query,
  ordering,
  collapsed,
  onToggle,
}: {
  schema: ModelSchema
  modelRef: ModelRef
  /** Null while they load. */
  groups: GroupHeader[] | null
  groupBy: string
  columns: string[]
  query: string
  ordering: string
  collapsed: string[]
  onToggle: (key: string) => void
}) {
  const workflow = schema.workflow?.field === groupBy ? schema.workflow : null
  const [dragging, setDragging] = useState<RecordEnvelope | null>(null)
  const [move, setMove] = useState<Move | null>(null)
  const [moving, setMoving] = useState(false)
  const path = `/data/${modelRef.app_label}/${modelRef.model}/`

  const stepsOf = (record: RecordEnvelope) =>
    workflow && record.workflow ? workflow.transitions.filter((t) => record.workflow?.available.includes(t.name)) : []
  const stepTo = (key: string) => (dragging ? stepsOf(dragging).find((t) => t.to === key) : undefined)

  const ask = async (record: RecordEnvelope, transition: WorkflowTransition) => {
    try {
      // A list's records carry no per-record sentences ("creates a draft invoice for Rs 17 lakh"): fetch this one.
      const full = await apiGet<RecordEnvelope>(`${path}${record.id}/`)
      if (!full.workflow?.available.includes(transition.name)) {
        toast({ kind: 'error', message: full.workflow?.held_back?.join(' ') || `${record.display} can’t take that step now.` })
        emitRecordChanged(modelRef, full)
        return
      }
      // A step that wants something first is taken from the record, where it can be read and fixed.
      const gate = full.workflow.gates?.[transition.name]
      if (gate) {
        const missing = gate.problems.map((problem) => problem.text).join(' ')
        toast({ kind: 'error', message: `${missing || `${transition.label} needs a reason.`} Open ${full.display} to go ahead.` })
        return
      }
      setMove({
        record: full,
        transition,
        question:
          full.workflow.confirms?.[transition.name] ??
          transition.confirm ??
          transition.hint ??
          'The move is recorded in its activity. Dragging the card back won’t undo it.',
      })
    } catch (error) {
      toast({ kind: 'error', message: errorMessage(error) })
    }
  }

  const run = async () => {
    if (!move || moving) return
    setMoving(true)
    try {
      const saved = await apiSend<RecordEnvelope>('POST', `${path}${move.record.id}/transitions/${move.transition.name}/`)
      emitRecordChanged(modelRef, saved)
      const to = workflow?.states.find((s) => s.value === move.transition.to)?.label ?? move.transition.to
      toast({ message: `${saved.display} moved to ${to}` })
    } catch (error) {
      toast({ kind: 'error', message: error instanceof ApiError ? error.message : 'Could not reach the API.' })
    } finally {
      setMoving(false)
      setMove(null)
    }
  }

  if (!groups) {
    return (
      <div className="list-board" aria-busy="true">
        {Array.from({ length: 4 }, (_, index) => (
          <section key={index} className="board-column">
            <Skeleton className="m-[var(--space-4)] h-4 w-24" />
            <CardSkeletons count={3} />
          </section>
        ))}
      </div>
    )
  }

  const sumField = columns.find((name) => schema.fields[name]?.type === 'currency')

  return (
    <div className="list-board" role="list" aria-label={`${schema.verbose_name_plural} by ${schema.fields[groupBy].label.toLowerCase()}`}>
      {groups.map((group) => {
        const state = workflow?.states.find((s) => s.value === group.key)
        const step = stepTo(group.key)
        const sum = sumField && group.sums[sumField] != null && !group.muted ? aggregateDisplay('currency', group.sums[sumField]) : null
        return (
          <BoardColumn
            key={group.key}
            group={group}
            slim={collapsed.includes(group.key) || group.count === 0 || group.filter === null}
            sum={sum}
            glyph={
              state && (
                <span className={`board-column__glyph status-chip--${state.tone}`}>
                  <StateGlyph tone={state.tone} progress={stageProgress(workflow, state.value)} />
                </span>
              )
            }
            drop={!dragging ? null : step ? 'open' : String(dragging.values[groupBy]) === group.key ? null : 'shut'}
            onDrop={() => {
              if (dragging && step) void ask(dragging, step)
              setDragging(null)
            }}
            onToggle={() => onToggle(group.key)}
            path={path}
            query={query}
            ordering={ordering}
            version={groups}
            card={(record) => (
              <BoardCard
                key={record.id}
                schema={schema}
                modelRef={modelRef}
                columns={columns}
                record={record}
                draggable={stepsOf(record).length > 0}
                dragged={dragging?.id === record.id}
                onDrag={(on) => setDragging(on ? record : null)}
              />
            )}
          />
        )
      })}

      <AlertDialog open={move != null} onOpenChange={(open) => !open && !moving && setMove(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {move?.transition.label}: {move?.record.display}?
            </AlertDialogTitle>
            <AlertDialogDescription>{move?.question}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={moving}>Go back</AlertDialogCancel>
            <AlertDialogAction
              disabled={moving}
              onClick={(event) => {
                // Stays open, saying so, until the server has answered.
                event.preventDefault()
                void run()
              }}
            >
              {moving ? `${move?.transition.label}…` : move?.transition.label}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function BoardColumn({
  group,
  slim,
  sum,
  glyph,
  drop,
  onDrop,
  onToggle,
  path,
  query,
  ordering,
  version,
  card,
}: {
  group: GroupHeader
  /** Folded, or with nothing in it: its name on its side, still in its place on the path. */
  slim: boolean
  sum: { short: string; exact: string } | null
  glyph: React.ReactNode
  /** While a card is held: whether it may be dropped here. */
  drop: 'open' | 'shut' | null
  onDrop: () => void
  onToggle: () => void
  path: string
  query: string
  ordering: string
  /** Changes when the groups were counted again: the cards may have moved too. */
  version: unknown
  card: (record: RecordEnvelope) => React.ReactNode
}) {
  const [records, setRecords] = useState<RecordEnvelope[] | null>(null)
  const [limit, setLimit] = useState(COLUMN_PAGE)
  const [error, setError] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [over, setOver] = useState(false)
  const generation = useRef(0)
  const filter = group.filter

  useEffect(() => {
    if (slim || filter === null) return
    const gen = ++generation.current
    const search = new URLSearchParams(query)
    search.append('filter', filter)
    search.set('ordering', ordering)
    search.set('limit', String(limit))
    search.set('offset', '0')
    // The cards on screen stay while newer ones are on their way: a move never blanks the board.
    apiGet<ListResponse>(`${path}?${search}`)
      .then((response) => {
        if (generation.current !== gen) return
        setRecords(response.results)
        setError(null)
      })
      .catch((failure: unknown) => {
        if (generation.current === gen) setError(errorMessage(failure))
      })
  }, [slim, filter, path, query, ordering, limit, version, attempt])

  const name = group.restricted ? 'Restricted' : (group.label ?? '')
  const left = records ? group.count - records.length : 0
  return (
    <section
      role="listitem"
      aria-label={`${name}, ${group.count}`}
      className={cn(
        'board-column',
        slim && 'board-column--slim',
        group.count === 0 && 'board-column--empty',
        drop === 'open' && 'board-column--open',
        drop === 'shut' && 'board-column--shut',
        drop === 'open' && over && 'board-column--over',
      )}
      onDragOver={(event) => {
        if (drop !== 'open') return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'move'
        setOver(true)
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOver(false)
      }}
      onDrop={(event) => {
        event.preventDefault()
        setOver(false)
        onDrop()
      }}
    >
      <button
        type="button"
        className="board-column__head"
        aria-expanded={!slim}
        disabled={group.count === 0 || filter === null}
        title={slim ? `${name}: ${group.count}. Open this column.` : 'Fold this column'}
        onClick={onToggle}
      >
        {glyph}
        <span className="board-column__name">{name}</span>
        <span className="board-column__count">{group.count.toLocaleString()}</span>
        {sum && (
          <span className="board-column__sum" title={sum.exact}>
            {sum.short}
          </span>
        )}
      </button>
      {!slim && (
        <div className="board-column__cards">
          {error ? (
            <div className="board-column__error" role="alert">
              <CloudOff aria-hidden />
              <p>{error}</p>
              <button type="button" className="board-column__more" onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </button>
            </div>
          ) : records ? (
            records.map(card)
          ) : (
            <CardSkeletons count={Math.min(group.count, 4)} />
          )}
          {!error && left > 0 && (
            <button type="button" className="board-column__more" onClick={() => setLimit((n) => n + COLUMN_PAGE)}>
              Show {Math.min(left, COLUMN_PAGE)} more
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function BoardCard({
  schema,
  modelRef,
  columns,
  record,
  draggable,
  dragged,
  onDrag,
}: {
  schema: ModelSchema
  modelRef: ModelRef
  columns: string[]
  record: RecordEnvelope
  draggable: boolean
  dragged: boolean
  onDrag: (on: boolean) => void
}) {
  const card = boardCard(schema, columns, record)
  const foot = card.count || card.amount
  return (
    <RecordRef
      model={modelRef}
      id={record.id}
      surface="peek"
      className={cn('board-card', isRecordHeld(modelRef, record.id) && 'board-card--open', dragged && 'board-card--dragged')}
      draggable={draggable}
      data-movable={draggable || undefined}
      onDragStart={(event) => {
        event.dataTransfer.effectAllowed = 'move'
        onDrag(true)
      }}
      onDragEnd={() => onDrag(false)}
    >
      {(card.identifier || card.person) && (
        <span className="board-card__top">
          {card.identifier && <span className="board-card__id">{card.identifier}</span>}
          {card.person && (
            <span className="board-card__person" title={card.person}>
              <PersonMark name={card.person} />
              <span className="sr-only">{card.person}</span>
            </span>
          )}
        </span>
      )}
      <span className="board-card__title">{card.title}</span>
      {card.subtitle && <span className="board-card__subtitle">{card.subtitle}</span>}
      {(card.chips.length > 0 || card.date) && (
        <span className="board-card__chips">
          {card.chips.map((chip) => (
            <StatusChip key={chip.name} label={chip.label} tone={chip.tone} />
          ))}
          {card.date && (
            <span className="board-card__date" title={card.date.label}>
              <CalendarDays aria-hidden />
              {card.date.text}
            </span>
          )}
        </span>
      )}
      {foot && (
        <span className="board-card__foot">
          <span title={card.countLabel ?? undefined}>{card.count}</span>
          {card.amount && (
            <span className="board-card__amount" title={`${card.amount.label}: ${card.amount.exact}`}>
              {card.amount.short}
            </span>
          )}
        </span>
      )}
    </RecordRef>
  )
}

function CardSkeletons({ count }: { count: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="board-card board-card--loading">
          <Skeleton className="h-3 w-20" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      ))}
    </>
  )
}
