import { describe, expect, it } from 'vitest'
import { placeInSequence, type RecordSequence } from './sequence'

const run = (ids: number[], total = ids.length): RecordSequence => ({
  app_label: 'clearance',
  model: 'job',
  ids,
  total,
  query: '',
  ordering: 'name',
  pageSize: 100,
})
const job = { app_label: 'clearance', model: 'job' }

describe('placeInSequence', () => {
  it('finds a record and its neighbours', () => {
    expect(placeInSequence(run([4, 9, 2]), job, 9)).toMatchObject({ position: 2, total: 3, previous: 4, next: 2, more: false })
  })
  it('has no previous at the start and no next at the end', () => {
    expect(placeInSequence(run([4, 9]), job, 4)?.previous).toBeNull()
    expect(placeInSequence(run([4, 9]), job, 9)?.next).toBeNull()
  })
  it('says there is more when the run held is shorter than the list', () => {
    expect(placeInSequence(run([4, 9], 250), job, 9)).toMatchObject({ next: null, more: true })
  })
  it('gives nothing for a record outside the run, or another model', () => {
    expect(placeInSequence(run([4, 9]), job, 77)).toBeNull()
    expect(placeInSequence(run([4, 9]), { app_label: 'core', model: 'contact' }, 4)).toBeNull()
    expect(placeInSequence(null, job, 4)).toBeNull()
  })
})
