/**
 * A small CSV reader: quoted cells, doubled quotes, commas and line breaks
 * inside quotes, CRLF, a byte-order mark, and `;` or tab separated sheets
 * (Excel in many locales saves those). Returns the header and the rows, every
 * cell as text. Nothing here decides what a cell means; the server does.
 */
export interface Sheet {
  columns: string[]
  rows: string[][]
}

export function sniffSeparator(text: string): string {
  const firstLine = text.slice(0, text.search(/\r?\n|$/))
  const counts = [',', ';', '\t'].map((sep) => [sep, firstLine.split(sep).length] as const)
  return counts.reduce((best, next) => (next[1] > best[1] ? next : best))[0]
}

export function parseCsv(input: string): Sheet {
  const text = input.replace(/^\uFEFF/, '')
  const sep = sniffSeparator(text)
  const rows: string[][] = []
  let row: string[] = []
  let cell = ''
  let quoted = false
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (quoted) {
      if (ch === '"') {
        if (text[i + 1] === '"') {
          cell += '"'
          i++
        } else quoted = false
      } else cell += ch
    } else if (ch === '"' && cell === '') quoted = true
    else if (ch === sep) {
      row.push(cell)
      cell = ''
    } else if (ch === '\n' || ch === '\r') {
      if (ch === '\r' && text[i + 1] === '\n') i++
      row.push(cell)
      rows.push(row)
      row = []
      cell = ''
    } else cell += ch
  }
  if (cell !== '' || row.length) {
    row.push(cell)
    rows.push(row)
  }
  const nonEmpty = rows.filter((r) => r.some((c) => c.trim() !== ''))
  const [header = [], ...body] = nonEmpty
  return { columns: header.map((c) => c.trim()), rows: body }
}
