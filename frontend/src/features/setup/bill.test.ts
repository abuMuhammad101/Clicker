import { describe, expect, it } from 'vitest'
import type { Live } from '@/features/guide/QuickAdd'
import type { GuideStep } from '@/features/guide/guide'
import type { RecordEnvelope } from '@/types/record'
import { exampleBill } from './bill'

// Made-up kinds of thing on purpose: only what each step declares may decide where it goes.
const step = (model: string, bill: GuideStep['bill']) => ({ app_label: 'x', model, route: `/x/${model}`, bill }) as GuideStep
const place = step('place', { part: 'from', detail: 'town' })
const thing = step('thing', { part: 'line', price: 'cost', unit: 'per' })
const count = step('count', { part: 'shelf' })
const person = step('person', { part: 'by' })
const buyer = step('buyer', { part: 'for' })
const steps = [place, thing, count, person, buyer]

const live = (s: GuideStep, names: string[], values = {}, fields = {}, at?: number) =>
  ({
    route: s.route,
    names,
    values,
    place: at,
    schema: { fields: { ...Object.fromEntries(names.map((name) => [name, {}])), ...fields } },
  }) as unknown as Live
const record = (id: number, display: string, values = {}) => ({ id, display, values }) as RecordEnvelope

const lives = {
  [place.route]: live(place, ['name', 'town']),
  [thing.route]: live(thing, ['name', 'per', 'cost'], {}, { per: { choices: [{ value: 'kg', label: 'Kilogram' }] } }),
  [person.route]: live(person, ['name', 'at'], {}, { at: { target: { app_label: 'x', model: 'place' } } }),
  [buyer.route]: live(buyer, ['name']),
}
const records = {
  [place.route]: [record(2, 'Clifton'), record(1, 'Saddar', { town: 'Karachi' })],
  [thing.route]: [record(8, 'Pine nuts', { per: 'kg', cost: '9500.00' }), record(7, 'Ajwa', { per: 'kg', cost: '2400.50' })],
  [person.route]: [record(5, 'Sana', { at: 2 }), record(4, 'Bilal', { at: 1 })],
  [buyer.route]: [record(9, 'Bismillah Sweets')],
}

describe('the example bill', () => {
  it('knows nothing until something is answered', () => {
    expect(exampleBill({ steps: [], records: {}, lives: {} })).toMatchObject({ from: undefined, line: undefined, complete: false })
  })

  it('shows what is being typed, before it is added', () => {
    const typing = { ...lives, [thing.route]: live(thing, ['name', 'per', 'cost'], { name: 'Almonds', cost: '30' }) }
    expect(exampleBill({ steps, records, lives: typing, asking: thing }).line).toMatchObject({ name: 'Almonds', draft: true, total: '30' })
  })

  it('is made out from the shelf being counted, for what was counted there, by someone who works there', () => {
    const counting = { ...lives, [count.route]: live(count, ['quantity'], { '2:8': '9', '1:7': '40' }, {}, 1) }
    const bill = exampleBill({ steps, records, lives: counting, asking: count })
    expect(bill.from).toMatchObject({ name: 'Saddar', detail: 'Karachi' })
    expect(bill.line).toMatchObject({ name: 'Ajwa', quantity: 5, unit: 'kilogram', total: '12002.50' })
    expect(bill.by?.name).toBe('Bilal')
    expect(bill.shelf).toEqual({ place: 'Saddar', from: '40', to: '35' })
    expect(bill.complete).toBe(true)
  })

  it('never sells more than was counted, and says nothing of a shelf that has none', () => {
    const at = (value: string) =>
      exampleBill({ steps, records, lives: { ...lives, [count.route]: live(count, ['quantity'], { '1:7': value }, {}, 1) }, asking: count })
    expect(at('3').shelf).toEqual({ place: 'Saddar', from: '3', to: '2' })
    expect(at('0').shelf).toBeUndefined()
  })

  it('leaves a skipped answer unknown, and is not complete without a customer or a price', () => {
    const bill = exampleBill({ steps, records: { [buyer.route]: records[buyer.route] }, lives })
    expect(bill.line).toBeUndefined()
    expect(bill.complete).toBe(false)
  })

  it('bills for their own word when nothing they add has a price', () => {
    const bill = exampleBill({ steps: [place, person, buyer], records, lives, word: 'Project' })
    expect(bill.line).toMatchObject({ name: 'Project', detail: 'Priced on each project' })
    expect(bill.line?.total).toBeUndefined()
    expect(bill.complete).toBe(true)
  })
})
