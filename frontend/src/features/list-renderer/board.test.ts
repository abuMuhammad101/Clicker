import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest'
import { stageProgress } from '@/components/stageProgress'
import { differsFromView, EMPTY_LIST_STATE, listStateFromSearch, listStateToSearch, toViewState } from '@/lib/listQuery'
import type { RecordEnvelope } from '@/types/record'
import type { ModelSchema } from '@/types/schema'
import { boardCard } from './boardCard'
import { columnsThatFit } from './listColumns'

const schema = {
  verbose_name: 'case',
  verbose_name_plural: 'cases',
  fields: {
    customer: { type: 'many_to_one', label: 'Customer' },
    number: { type: 'text', label: 'Number', assigned: true },
    goods: { type: 'text', label: 'Goods' },
    price: { type: 'currency', label: 'Unit price' },
    risk: { type: 'selection', label: 'Risk', choices: [{ value: 'high', label: 'High' }], tones: { high: 'danger' } },
    owner: { type: 'many_to_one', label: 'Owner', people: true },
    days: { type: 'integer', label: 'Days in stage' },
    total: { type: 'currency', label: 'Total' },
  },
} as unknown as ModelSchema
const COLUMNS = Object.keys(schema.fields)

const record = {
  id: 7,
  display: 'CASE-7 · Acme',
  values: { customer: 3, number: 'CASE-7', goods: 'Pumps', price: '10.00', risk: 'high', owner: 9, days: 1, total: '398000.00' },
  labels: { customer: 'Acme', owner: 'Rashid Baloch' },
} as unknown as RecordEnvelope

describe('a list as a board', () => {
  it('lives in the URL with its grouping, and means nothing without one', () => {
    const board = { ...EMPTY_LIST_STATE, groupBy: 'state', layout: 'board' as const }
    const search = listStateToSearch(board)
    expect(search.get('layout')).toBe('board')
    expect(listStateFromSearch(search).layout).toBe('board')
    expect(listStateToSearch({ ...board, groupBy: null }).get('layout')).toBeNull()
    expect(toViewState({ ...board, groupBy: null }).layout).toBeNull()
    expect(listStateFromSearch(new URLSearchParams('group=state&layout=gallery')).layout).toBeNull()
  })

  it('counts switching a view to a board as a change to it', () => {
    const view = toViewState({ ...EMPTY_LIST_STATE, groupBy: 'state' })
    expect(differsFromView({ ...EMPTY_LIST_STATE, groupBy: 'state' }, view)).toBe(false)
    expect(differsFromView({ ...EMPTY_LIST_STATE, groupBy: 'state', layout: 'board' }, view)).toBe(true)
  })
})

describe('boardCard', () => {
  it('places the list’s columns by what they are', () => {
    expect(boardCard(schema, COLUMNS, record)).toMatchObject({
      title: 'Acme',
      identifier: 'CASE-7',
      person: 'Rashid Baloch',
      subtitle: 'Pumps',
      chips: [{ label: 'High', tone: 'danger' }],
      count: '1 day in stage',
    })
  })

  it('withholds the name of a linked record this user can’t see', () => {
    const hidden = { ...record, labels: { customer: null, owner: null }, restricted: { customer: true, owner: true } }
    const card = boardCard(schema, COLUMNS, hidden as unknown as RecordEnvelope)
    expect([card.title, card.person]).toEqual(['Restricted', 'Restricted'])
  })

  it('leaves out what is empty instead of drawing it', () => {
    const bare = { ...record, values: { customer: 3 } } as unknown as RecordEnvelope
    expect(boardCard(schema, COLUMNS, bare)).toMatchObject({ identifier: null, person: null, chips: [], count: null, amount: null })
  })
})

describe('stageProgress', () => {
  const path = ['a', 'b', 'c', 'd', 'e']
  it('is how far along a long path a state is', () => {
    expect([stageProgress({ path }, 'a'), stageProgress({ path }, 'c'), stageProgress({ path }, 'e')]).toEqual([0, 0.5, 1])
  })
  it('says nothing for a short path or a state off it', () => {
    expect(stageProgress({ path: ['draft', 'posted'] }, 'draft')).toBeNull()
    expect(stageProgress({ path }, 'cancelled')).toBeNull()
  })
})

describe('columnsThatFit', () => {
  // No stylesheet here: every token reads as its fallback.
  beforeAll(() => {
    vi.stubGlobal('document', { documentElement: null })
    vi.stubGlobal('getComputedStyle', () => ({ getPropertyValue: () => '' }))
  })
  afterAll(() => vi.unstubAllGlobals())

  it('keeps the lead, the state and the final amount before the rest, in the schema’s order', () => {
    expect(columnsThatFit(schema, COLUMNS, 480)).toEqual(['customer', 'risk', 'total'])
  })
  it('shows everything when there is room', () => {
    expect(columnsThatFit(schema, COLUMNS, 5000)).toEqual(COLUMNS)
  })
})
