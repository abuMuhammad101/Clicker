import { describe, expect, it } from 'vitest'
import { parseCsv } from './csv'

describe('parseCsv', () => {
  it('reads quotes, commas and line breaks inside cells', () => {
    const sheet = parseCsv('\uFEFFName,Notes\r\n"Makran, Ltd","Two ""big""\nboxes"\r\n\r\nBolan,\n')
    expect(sheet.columns).toEqual(['Name', 'Notes'])
    expect(sheet.rows).toEqual([
      ['Makran, Ltd', 'Two "big"\nboxes'],
      ['Bolan', ''],
    ])
  })

  it('reads semicolon and tab separated sheets', () => {
    expect(parseCsv('a;b\n1;2').rows).toEqual([['1', '2']])
    expect(parseCsv('a\tb\n1\t2').rows).toEqual([['1', '2']])
  })
})
