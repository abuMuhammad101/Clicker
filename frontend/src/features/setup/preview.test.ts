import { describe, expect, it } from 'vitest'
import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import type { RecordEnvelope } from '@/types/record'
import { previewGrid, previewList } from './preview'

// Made-up kinds of thing on purpose: only the schema and the step's declaration may decide the shape.
const step = (extra: Partial<GuideStep>) => ({ route: '/x/thing', ...extra }) as GuideStep
const live = (names: string[], fields: object, values = {}, place?: number) =>
  ({ route: '/x/thing', names, values, place, schema: { fields } }) as unknown as Live
const record = (id: number, display: string, values = {}, labels = {}) =>
  ({ id, display, values, labels }) as unknown as RecordEnvelope

const people = live(['name', 'job', 'at'], {
  name: { type: 'text' },
  job: { type: 'selection', choices: [{ value: 'a', label: 'Accounts' }] },
  at: { type: 'many_to_one' },
})

describe('the page a setup step is making', () => {
  it('groups by what each one belongs to, and reads choices as words', () => {
    const groups = previewList(
      step({}),
      people,
      [record(2, 'Sana', { job: 'a', at: 1 }, { at: 'Saddar' }), record(1, 'Bilal', { at: 2 }, { at: 'Clifton' })],
      false,
    )
    expect(groups.map((g) => g.title)).toEqual(['Saddar', 'Clifton'])
    expect(groups[0].rows[0]).toMatchObject({ name: 'Sana', detail: 'Accounts' })
    expect(groups[1].rows[0].detail).toBeUndefined()
  })

  it('shows a price and its unit, and what is being typed first', () => {
    const things = live(
      ['name', 'per', 'cost'],
      { name: { type: 'text' }, per: { type: 'selection', choices: [{ value: 'kg', label: 'Kilogram' }] }, cost: { type: 'currency' } },
      { name: 'Figs', cost: '30' },
    )
    const [group] = previewList(step({ bill: { part: 'line', price: 'cost', unit: 'per' } }), things, [record(1, 'Nuts', { per: 'kg', cost: '9.00' })], true)
    expect(group.rows.map((r) => [r.id, r.name, r.price, r.detail])).toEqual([
      ['draft', 'Figs', '30', undefined],
      [1, 'Nuts', '9.00', 'per kilogram'],
    ])
  })

  it('lays a count out by place, leaving what was not counted unknown', () => {
    const counting = step({
      each: { field: 'thing', rows: [{ id: 7, display: 'Nuts', hint: 'kilogram' }] },
      per: { field: 'place', rows: [{ id: 1, display: 'Saddar', hint: '' }, { id: 2, display: 'Clifton', hint: '' }] },
    })
    const grid = previewGrid(counting, live(['quantity'], {}, { '1:7': '40', '2:7': '' }, 2))
    expect(grid.rows[0].cells).toEqual(['40', undefined])
    expect(grid.rows[0].total).toBe('40')
    expect(grid.at).toBe(2)
    expect(previewGrid(counting, undefined).rows[0].total).toBeUndefined()
  })
})
