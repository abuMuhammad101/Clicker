import { useSyncExternalStore } from 'react'
import { ApiError, apiGet, apiSend } from '@/lib/api'
import { emitRecordChanged, type ModelRef } from '@/records'
import type { RecordEnvelope } from '@/types/record'
import type { ConversationSummary, Home, PlanBlock, Reply, Turn } from './types'

/**
 * The conversation, held once for the whole app. The page and the panel are
 * two containers around the same state, so opening the panel full screen (or
 * walking to another list with it open) never loses the thread.
 */
export interface Session {
  panelOpen: boolean
  conversation: ConversationSummary | null
  turns: Turn[]
  /** What was just said, shown at once while the answer is on its way. */
  saying: string | null
  loading: boolean
  /** A plan being confirmed, dismissed or undone. */
  settling: number | null
  error: string | null
  home: Home | null
}

/** The page a sentence was said on, so "this job" means the one that is open. */
export interface Context extends ModelRef {
  id?: number
}

const EMPTY = { conversation: null, turns: [], saying: null, loading: false, settling: null, error: null }
let state: Session = { ...EMPTY, panelOpen: false, home: null }
const listeners = new Set<() => void>()
/** Goes up whenever the conversation is swapped, so a late answer to the old one is dropped. */
let generation = 0

function set(next: Partial<Session>) {
  state = { ...state, ...next }
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}

export const session = () => state
export function useSession() {
  return useSyncExternalStore(subscribe, session, session)
}

const messageOf = (error: unknown) => (error instanceof ApiError ? (error.validation?.text?.[0] ?? error.message) : 'Something went wrong. Try again.')

export function setPanelOpen(panelOpen: boolean) {
  set({ panelOpen })
}

export function loadHome() {
  return apiGet<Home>('/command/')
    .then((home) => set({ home }))
    .catch(() => {
      // Starters and completions are a convenience: talking to Command still works without them.
    })
}

export function startNew() {
  generation += 1
  set(EMPTY)
}

export async function openConversation(id: number) {
  if (state.conversation?.id === id) return
  const mine = ++generation
  set({ ...EMPTY, loading: true })
  try {
    const { conversation, turns } = await apiGet<{ conversation: ConversationSummary; turns: Turn[] }>(`/command/${id}/`)
    if (mine === generation) set({ conversation, turns, loading: false })
  } catch (error) {
    if (mine === generation) set({ loading: false, error: error instanceof ApiError && error.status === 404 ? 'That conversation isn’t here any more.' : messageOf(error) })
  }
}

export async function forgetConversation(id: number) {
  await apiSend('DELETE', `/command/${id}/`)
  if (state.home) set({ home: { ...state.home, conversations: state.home.conversations.filter((c) => c.id !== id) } })
  if (state.conversation?.id === id) startNew()
}

/** Say something. Resolves with the conversation's id, or null when it didn't get through. */
export async function say(text: string, context?: Context | null): Promise<number | null> {
  const said = text.trim()
  if (!said || state.saying || state.settling) return null
  const mine = generation
  set({ saying: said, error: null })
  try {
    const reply = await apiSend<Reply>('POST', '/command/', {
      text: said,
      ...(state.conversation ? { conversation: state.conversation.id } : {}),
      ...(context ? { context } : {}),
    })
    if (mine !== generation) return null
    receive(reply)
    return reply.conversation.id
  } catch (error) {
    if (mine === generation) set({ saying: null, error: messageOf(error) })
    return null
  }
}

export async function settle(plan: number, action: 'confirm' | 'dismiss' | 'undo') {
  if (state.saying || state.settling) return
  const mine = generation
  set({ settling: plan, error: null })
  try {
    const reply = await apiSend<Reply>('POST', `/command/plans/${plan}/`, { do: action })
    if (mine === generation) receive(reply)
  } catch (error) {
    if (mine === generation) set({ settling: null, error: messageOf(error) })
  }
}

function receive(reply: Reply) {
  const before = plansIn(state.turns)
  const turns = [...withPlans(state.turns, reply.plans), ...reply.turns]
  const conversations = state.home
    ? [reply.conversation, ...state.home.conversations.filter((c) => c.id !== reply.conversation.id)]
    : null
  set({
    conversation: reply.conversation, turns, saying: null, settling: null,
    ...(state.home && conversations ? { home: { ...state.home, conversations } } : {}),
  })
  for (const plan of reply.plans) {
    if ((plan.status === 'done' || plan.status === 'undone') && before.get(plan.id) !== plan.status) announce(plan)
  }
}

function plansIn(turns: Turn[]) {
  const found = new Map<number, string>()
  for (const turn of turns) for (const block of turn.body?.blocks ?? []) if (block.type === 'plan') found.set(block.id, block.status)
  return found
}

/** Cards further up, brought up to what each plan is now. */
export function withPlans(turns: Turn[], plans: PlanBlock[]): Turn[] {
  const now = new Map(plans.map((plan) => [plan.id, plan]))
  return turns.map((turn) =>
    turn.body?.blocks.some((block) => block.type === 'plan' && now.has(block.id))
      ? { ...turn, body: { ...turn.body, blocks: turn.body.blocks.map((block) => (block.type === 'plan' ? (now.get(block.id) ?? block) : block)) } }
      : turn,
  )
}

/** How many changed records are read back to refresh what is on screen; past this, the page's own reload is soon enough. */
const ANNOUNCED = 12

/** Tell whatever is on screen (the list behind the panel, an open record) that these records changed. */
function announce(plan: PlanBlock) {
  const seen = plan.effects.filter((e) => e.model && e.id && !e.minor).slice(0, ANNOUNCED)
  for (const { model, id } of seen) {
    apiGet<RecordEnvelope>(`/data/${model!.app_label}/${model!.model}/${id}/`)
      .then((record) => emitRecordChanged(model!, record))
      .catch(() => {
        // It may have left this person's view (reassigned, archived): nothing on screen to refresh.
      })
  }
}
