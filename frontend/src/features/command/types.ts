import type { ModelRef } from '@/records'
import type { Tone } from '@/types/schema'

/** Mirrors backend/command: a conversation is turns, and Command's turns are text and a few kinds of block. */

export interface Cell {
  field: string
  label_of: string
  type: string
  value: string | number | boolean | null
  label?: string | null
  tone?: Tone | null
}

export interface ShownChange {
  field: string
  label: string
  type: string
  before: string | number | null
  after: string | number | null
  /** The stages passed through on the way, when one plan takes several steps. */
  /** Set when the field is a choice with states: its values speak for themselves. */
  after_tone?: Tone | null
  via?: (string | number | null)[]
}

export interface Effect {
  main: boolean
  /** Records this person can't open: counted, never named. */
  unseen?: number
  action?: string
  model?: ModelRef
  kind?: string
  kinds?: string
  icon?: string | null
  /** A kind of record with no list of its own (a bill's lines): said as a count. */
  minor?: boolean
  id?: number | null
  display?: string
  made?: boolean
  changes?: ShownChange[]
  more_changes?: number
}

export type PlanStatus = 'proposed' | 'done' | 'dismissed' | 'undone' | 'replaced'

export interface PlanBlock {
  type: 'plan'
  id: number
  status: PlanStatus
  title: string
  effects: Effect[]
  left_out: { reason: string; count: number; records: string[] }[]
  notes: string[]
  can_undo: boolean
}

export interface FigureBlock {
  type: 'figure'
  label: string
  value: string
  kind: string
  link: string
  help?: string | null
  before?: { label: string; value: string; link: string }
  change?: number | null
}

export interface RecordsBlock {
  type: 'records'
  model: ModelRef
  icon?: string | null
  kinds: string
  total: number
  link: string
  rows: { id: number; display: string; cells: Cell[] }[]
}

export interface BreakdownBlock {
  type: 'breakdown'
  label: string
  kind: string
  link: string
  bars: { label: string; value: string; count: number; tone?: Tone | null; link: string | null }[]
}

export interface RecordBlock {
  type: 'record'
  model: ModelRef
  icon?: string | null
  kind: string
  id: number
  display: string
  state: Cell | null
  facts: Cell[]
  figures: { label: string; value: string; kind: string; tone?: string }[]
}

export interface ChoicesBlock {
  type: 'choices'
  choices: { label: string; say: string }[]
}

export interface AttentionBlock {
  type: 'attention'
  tasks: {
    model: ModelRef
    icon?: string | null
    label: string
    count: number
    kinds: string
    records: { id: number; display: string; state: string }[]
    say: string | null
  }[]
  alerts: { label: string; value: string; kind: string; kinds: string; icon?: string | null; link: string }[]
}

export interface HistoryBlock {
  type: 'history'
  model: ModelRef
  id: number
  entries: { id: number; at: string; action: string; who: string; summary: string; changes: ShownChange[] }[]
  more: number
}

export interface HelpBlock {
  type: 'help'
  sections: { title: string; text: string; examples: string[] }[]
}

export type Block =
  | PlanBlock
  | FigureBlock
  | RecordsBlock
  | BreakdownBlock
  | RecordBlock
  | ChoicesBlock
  | AttentionBlock
  | HistoryBlock
  | HelpBlock

export interface Turn {
  id: number
  speaker: 'person' | 'command'
  text: string
  at: string
  body?: { steps: string[]; unused: string[]; blocks: Block[]; suggestions: string[] }
}

export interface ConversationSummary {
  id: number
  title: string
  updated_at: string
}

export interface Reply {
  conversation: ConversationSummary
  turns: Turn[]
  /** Every plan in the conversation as it is now: saying "yes" settles a card further up. */
  plans: PlanBlock[]
}

export interface Home {
  starters: string[]
  phrases: string[]
  conversations: ConversationSummary[]
}
