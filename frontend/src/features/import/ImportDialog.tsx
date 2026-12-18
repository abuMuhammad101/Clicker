import { useMemo, useRef, useState } from 'react'
import { CheckCircle2, FileUp, TriangleAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { ApiError, apiSend } from '@/lib/api'
import { cn } from '@/lib/utils'
import { parseCsv, type Sheet } from './csv'
import './import.css'

interface ImportField {
  name: string
  label: string
  type: string
  required: boolean
}

interface RowProblem {
  row: number
  ok: boolean
  errors: Record<string, string[]>
}

interface Report {
  fields: ImportField[]
  mapping: Record<string, string>
  missing_required: string[]
  total: number
  ready: number
  failed: number
  rows: RowProblem[]
  created: number
}

const MAX_BYTES = 5 * 1024 * 1024

/**
 * Bring a spreadsheet into any list. The browser only reads the file; the
 * server proposes how columns match fields, converts every cell, and checks
 * every row the same way a create does, then commits all passing rows in one
 * go (or none). Nothing here knows which model it is importing into.
 */
export function ImportDialog({
  open,
  onOpenChange,
  appLabel,
  model,
  singular,
  plural,
  onImported,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  appLabel: string
  model: string
  singular: string
  plural: string
  onImported: (count: number) => void
}) {
  const [fileName, setFileName] = useState<string | null>(null)
  const [sheet, setSheet] = useState<Sheet | null>(null)
  const [report, setReport] = useState<Report | null>(null)
  const [mapping, setMapping] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const path = `/data/${appLabel}/${model}/import/`

  function reset() {
    setFileName(null)
    setSheet(null)
    setReport(null)
    setMapping({})
    setError(null)
  }

  async function check(next: Sheet, nextMapping?: Record<string, string>) {
    setBusy(true)
    setError(null)
    try {
      const body = await apiSend<Report>('POST', path, {
        columns: next.columns,
        rows: next.rows,
        ...(nextMapping ? { mapping: nextMapping } : {}),
        commit: false,
      })
      setReport(body)
      setMapping(body.mapping)
    } catch (problem) {
      setError(messageOf(problem))
    } finally {
      setBusy(false)
    }
  }

  async function choose(file: File | undefined) {
    if (!file) return
    reset()
    if (file.size > MAX_BYTES) return setError('That file is over 5 MB. Split it into smaller sheets.')
    if (!/\.(csv|tsv|txt)$/i.test(file.name))
      return setError('Save the sheet as CSV first (File › Save as › CSV), then choose it here.')
    const parsed = parseCsv(await file.text())
    if (!parsed.columns.length || !parsed.rows.length) return setError('That file has no rows under its header.')
    setFileName(file.name)
    setSheet(parsed)
    void check(parsed)
  }

  function remap(column: number, field: string) {
    if (!sheet) return
    const next = { ...mapping }
    for (const key of Object.keys(next)) if (next[key] === field && field) delete next[key]
    if (field) next[String(column)] = field
    else delete next[String(column)]
    setMapping(next)
    void check(sheet, next)
  }

  async function commit(skipInvalid: boolean) {
    if (!sheet || !report) return
    setBusy(true)
    setError(null)
    try {
      const body = await apiSend<Report>('POST', path, {
        columns: sheet.columns,
        rows: sheet.rows,
        mapping,
        commit: true,
        skip_invalid: skipInvalid,
        file_name: fileName,
      })
      onImported(body.created)
      onOpenChange(false)
      reset()
    } catch (problem) {
      setError(messageOf(problem))
    } finally {
      setBusy(false)
    }
  }

  const labelOf = useMemo(() => Object.fromEntries((report?.fields ?? []).map((f) => [f.name, f.label])), [report])
  const columnOf = useMemo(() => Object.fromEntries(Object.entries(mapping).map(([c, f]) => [f, Number(c)])), [mapping])
  const canImport = report && !report.missing_required.length && report.ready > 0

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset()
        onOpenChange(next)
      }}
    >
      <DialogContent className="import">
        <DialogHeader>
          <DialogTitle>Import {plural}</DialogTitle>
          <DialogDescription>
            Bring in a spreadsheet saved as CSV. Clicker checks every row first; nothing is added until you say so.
          </DialogDescription>
        </DialogHeader>

        {!sheet ? (
          <button
            type="button"
            className="import__drop"
            onClick={() => input.current?.click()}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => {
              event.preventDefault()
              void choose(event.dataTransfer.files[0])
            }}
          >
            <FileUp className="size-5" aria-hidden />
            <span className="import__drop-title">Choose a CSV file, or drop it here</span>
            <span className="import__drop-hint">The first row should name the columns. Up to 2,000 rows.</span>
          </button>
        ) : (
          <>
            <p className="import__file">
              {fileName} · {sheet.rows.length.toLocaleString()} row{sheet.rows.length === 1 ? '' : 's'} ·{' '}
              <button type="button" className="import__link" onClick={reset}>
                Choose another file
              </button>
            </p>

            {report && (
              <table className="import__map">
                <thead>
                  <tr>
                    <th scope="col">Column in your sheet</th>
                    <th scope="col">First value</th>
                    <th scope="col">Goes into</th>
                  </tr>
                </thead>
                <tbody>
                  {sheet.columns.map((column, index) => (
                    <tr key={index}>
                      <td className="import__col">{column || `Column ${index + 1}`}</td>
                      <td className="import__sample">{sheet.rows[0]?.[index] || '—'}</td>
                      <td>
                        <select
                          className={cn('import__select', !mapping[String(index)] && 'import__select--skip')}
                          aria-label={`Field for ${column || `column ${index + 1}`}`}
                          value={mapping[String(index)] ?? ''}
                          disabled={busy}
                          onChange={(event) => remap(index, event.target.value)}
                        >
                          <option value="">Don’t import</option>
                          {report.fields.map((field) => (
                            <option key={field.name} value={field.name}>
                              {field.label}
                              {field.required ? ' (required)' : ''}
                              {columnOf[field.name] !== undefined && columnOf[field.name] !== index ? ' · in use' : ''}
                            </option>
                          ))}
                        </select>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}

            {report && (
              <div className="import__result" aria-live="polite">
                {report.missing_required.length > 0 ? (
                  <p className="import__line import__line--bad">
                    <TriangleAlert className="size-4" aria-hidden />
                    Match a column to {report.missing_required.join(', ')}. Every {singular} needs it.
                  </p>
                ) : (
                  <p className={cn('import__line', report.failed ? 'import__line--bad' : 'import__line--good')}>
                    {report.failed ? <TriangleAlert className="size-4" aria-hidden /> : <CheckCircle2 className="size-4" aria-hidden />}
                    {report.ready.toLocaleString()} of {report.total.toLocaleString()} rows are ready
                    {report.failed ? `; ${report.failed.toLocaleString()} need fixing.` : '.'}
                  </p>
                )}
                {report.rows.length > 0 && (
                  <ul className="import__problems">
                    {report.rows.map((problem) => (
                      <li key={problem.row}>
                        <span className="import__row">Row {problem.row}</span>
                        <span>
                          {Object.entries(problem.errors)
                            .map(([field, messages]) => {
                              const where = columnOf[field] !== undefined ? sheet.columns[columnOf[field]] : labelOf[field]
                              return `${where ? `${where}: ` : ''}${messages[0]}`
                            })
                            .join(' ')}
                        </span>
                      </li>
                    ))}
                    {report.failed > report.rows.length && (
                      <li className="import__more">And {report.failed - report.rows.length} more.</li>
                    )}
                  </ul>
                )}
              </div>
            )}
          </>
        )}

        {error && (
          <p className="import__line import__line--bad" role="alert">
            <TriangleAlert className="size-4" aria-hidden />
            {error}
          </p>
        )}

        <input
          ref={input}
          type="file"
          accept=".csv,.tsv,.txt,text/csv"
          hidden
          onChange={(event) => {
            void choose(event.target.files?.[0])
            event.target.value = ''
          }}
        />

        <DialogFooter>
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          {report && report.failed > 0 && canImport ? (
            <Button disabled={busy} onClick={() => void commit(true)}>
              Import the {report.ready.toLocaleString()} that pass
            </Button>
          ) : (
            <Button disabled={busy || !canImport} onClick={() => void commit(false)}>
              {busy && report ? 'Checking…' : `Import ${report?.ready ? report.ready.toLocaleString() + ' ' : ''}${report?.ready === 1 ? singular : plural}`}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function messageOf(problem: unknown): string {
  if (problem instanceof ApiError && problem.validation) {
    const first = Object.values(problem.validation)[0]
    if (first?.length) return first[0]
  }
  return problem instanceof Error ? problem.message : 'Something went wrong. Try again.'
}
