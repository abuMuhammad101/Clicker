import { describe, expect, it } from 'vitest'
import { parsePrintPath, parseRecordPath, printPath } from './paths'

describe('print paths', () => {
  it('round-trips, and is not a record or list path', () => {
    const path = printPath({ app_label: 'billing', model: 'bill' }, 7)
    expect(path).toBe('/print/billing/bill/7')
    expect(parsePrintPath(path)).toEqual({ app_label: 'billing', model: 'bill', id: 7 })
    expect(parseRecordPath(path)).toBeNull()
  })
  it('refuses a new record, a list and a plain record path', () => {
    for (const path of ['/print/billing/bill/new', '/print/billing/bill', '/billing/bill/7', '/']) {
      expect(parsePrintPath(path)).toBeNull()
    }
  })
})
