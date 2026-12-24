import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { BlockView, shownColumns, shownValue } from './Blocks'
import { contextOf } from './CommandPanel'
import { parseCommandPath } from './CommandPage'
import { completions } from './complete'
import { withPlans } from './session'
import type { Cell, PlanBlock, Turn } from './types'

// The router reads the address as it loads; these run without a browser.
vi.hoisted(() => {
  vi.stubGlobal('window', { location: { pathname: '/', search: '' }, history: { state: null, replaceState() {} }, addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) })
})

const plan = (over: Partial<PlanBlock> = {}): PlanBlock => ({
  type: 'plan', id: 1, status: 'proposed', title: 'Approve 1 thing', left_out: [], notes: ['Read the receipt first.'], can_undo: false,
  effects: [
    { main: true, action: 'change', model: { app_label: 'any', model: 'thing' }, id: 4, display: 'T-4', changes: [{ field: 's', label: 'State', type: 'selection', before: 'Recorded', after: 'Approved', after_tone: 'positive' }] },
    { main: false, unseen: 2 },
  ],
  ...over,
})
const html = (block: PlanBlock) => renderToStaticMarkup(<BlockView block={block} onSay={() => {}} />)
const cell = (over: Partial<Cell>): Cell => ({ field: 'f', label_of: 'F', type: 'text', value: 'x', ...over })

describe('a plan', () => {
  it('shows what changes and asks, while it is only proposed', () => {
    const shown = html(plan())
    for (const text of ['Recorded', 'Approved', 'Read the receipt first.', 'Confirm', 'Cancel']) expect(shown).toContain(text)
    expect(shown).not.toContain('Undo')
  })
  it('counts records the person can’t open without naming them', () => {
    expect(html(plan())).toContain('2 records your role can’t open')
  })
  it('can’t be confirmed again once settled', () => {
    for (const status of ['done', 'dismissed', 'undone', 'replaced'] as const) expect(html(plan({ status }))).not.toContain('Confirm')
    expect(html(plan({ status: 'done', can_undo: true }))).toContain('Undo')
  })
  it('is brought up to date where it stands in the conversation', () => {
    const turns: Turn[] = [{ id: 1, speaker: 'command', text: '', at: '', body: { steps: [], unused: [], suggestions: [], blocks: [plan()] } }]
    expect(withPlans(turns, [plan({ status: 'done' })])[0].body!.blocks[0]).toMatchObject({ status: 'done' })
  })
})

describe('a short list', () => {
  it('leaves out columns that say nothing, and keeps the last three', () => {
    const state = cell({ field: 's', type: 'selection', value: 'a', label: 'A', tone: 'info' })
    const row = (id: number, value: string) => ({ id, display: `R-${id}`, cells: [cell({ value: null }), cell({ value }), state] })
    expect(shownColumns([row(1, 'a'), row(2, 'b')])).toEqual([1])
    expect(shownColumns([row(1, 'a')])).toEqual([1, 2])
    expect(shownColumns([{ id: 1, display: 'R', cells: [1, 2, 3, 4].map((n) => cell({ value: n })) }])).toEqual([1, 2, 3])
  })
})

describe('values', () => {
  it('never shows an absent value as a zero, nor a zero as absent', () => {
    expect(shownValue('currency', null)).toBe('—')
    expect(shownValue('currency', '0.00')).toMatch(/0$/)
    expect(shownValue('decimal', '2.50')).toBe('2.5')
    expect(shownValue('decimal', '100')).toBe('100')
  })
})

describe('finishing a sentence', () => {
  const phrases = ['Show bills', 'New bill ', 'How much is overdue?']
  it('offers what begins with it, then what holds its words', () => {
    expect(completions(phrases, 'sh')).toEqual(['Show bills'])
    expect(completions(phrases, 'bill')).toEqual(['Show bills', 'New bill '])
    expect(completions(phrases, 'overdue much')).toEqual(['How much is overdue?'])
  })
  it('stays quiet for one letter, a finished phrase and a stranger', () => {
    for (const typed of ['s', 'show bills', 'zebra']) expect(completions(phrases, typed)).toEqual([])
  })
})

describe('where it is', () => {
  it('knows its own addresses', () => {
    expect(parseCommandPath('/command')).toBeNull()
    expect(parseCommandPath('/command/12')).toBe(12)
    expect(parseCommandPath('/command/thing')).toBeUndefined()
  })
  it('reads the open page for “this one”', () => {
    expect(contextOf('/any/thing/4')).toEqual({ app_label: 'any', model: 'thing', id: 4 })
    expect(contextOf('/any/thing')).toEqual({ app_label: 'any', model: 'thing' })
    expect(contextOf('/any/thing/new')).toEqual({ app_label: 'any', model: 'thing' })
    expect(contextOf('/command/3')).toBeNull()
  })
})
