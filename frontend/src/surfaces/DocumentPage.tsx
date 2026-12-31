import { useEffect, useState } from 'react'
import QRCode from 'qrcode'
import { FileQuestion, Printer } from 'lucide-react'
import { StatePanel } from '@/components/StatePanel'
import { Button } from '@/components/ui/button'
import { isNumericType } from '@/fields/listRegistry'
import { apiGet, ApiError } from '@/lib/api'
import { formatDate, formatDateTime } from '@/lib/dates'
import { formatDecimal, formatMoney } from '@/lib/money'
import { cn } from '@/lib/utils'
import type { ModelRef } from '@/records'
import type { FieldType } from '@/types/schema'
import './document.css'

interface Fact {
  label: string
  type: FieldType
  value: string | number | null
}

interface PrintableDocument {
  title: string
  from: string
  /** The branch it comes from, its address and phone. */
  from_lines?: string[]
  /** Bank, account name and number: where the reader pays. */
  pay_to?: string[]
  to: { name: string; lines: { label: string; value: string }[] }
  facts: Fact[]
  columns: { name: string; label: string; type: FieldType }[]
  rows: Record<string, string | number | null>[]
  totals: Fact[]
  note: string
  /** A number an outside authority gave the document, printed as text and as a QR code. */
  stamp?: { label: string; code: string } | null
  /** Words under a line to be signed on the paper. */
  signature?: string
  not_final: string | null
}

/**
 * A record as the sheet of paper someone outside the company receives. What is on it, and in what order, comes
 * whole from the model's `Schema.document`; nothing here knows it is an invoice. Printing, and saving as a PDF,
 * are the browser's own.
 */
export function DocumentPage({ target }: { target: ModelRef & { id: number } }) {
  const { app_label, model, id } = target
  const [state, setState] = useState<{ document?: PrintableDocument; error?: ApiError }>({})

  useEffect(() => {
    let cancelled = false
    apiGet<PrintableDocument>(`/data/${app_label}/${model}/${id}/document/`)
      .then((document) => !cancelled && setState({ document }))
      .catch((error: ApiError) => !cancelled && setState({ error }))
    return () => {
      cancelled = true
    }
  }, [app_label, model, id])

  const sheet = state.document
  // The window's title is the name a browser gives the PDF it saves.
  const name = sheet ? [sheet.title, sheet.facts[0]?.value].filter(Boolean).join(' ') : 'Document'
  useEffect(() => {
    document.title = name
  }, [name])

  if (state.error) {
    return (
      <StatePanel
        icon={FileQuestion}
        className="state-panel--page"
        title="This document isn’t available"
        message={state.error.status === 404 ? 'It doesn’t exist, or you don’t have access to all of it.' : state.error.message}
      />
    )
  }
  if (!sheet) return <div className="boot-screen" aria-busy="true" />

  return (
    <div className="document-page">
      <div className="document-bar">
        <p className="document-bar__note">
          {sheet.not_final
            ? `This is ${sheet.not_final.toLowerCase()}, and says so on the page.`
            : 'To send it as a PDF, choose “Save as PDF” in the print window.'}
        </p>
        <Button onClick={() => window.print()} className="h-[var(--control-height)]">
          <Printer className="size-4" aria-hidden />
          Print or save as PDF
        </Button>
      </div>
      {/* Paper is white in dark mode too. */}
      <article className="document-sheet theme-light">
        <header className="document-head">
          <div>
            <h1 className="document-head__title">{sheet.title}</h1>
            {sheet.not_final && <p className="document-head__mark">{sheet.not_final}</p>}
          </div>
          {sheet.from && (
            <div>
              <p className="document-head__from">{sheet.from}</p>
              {sheet.from_lines?.map((line) => (
                <p key={line} className="document-head__line">
                  {line}
                </p>
              ))}
            </div>
          )}
        </header>
        <section className="document-meta">
          {sheet.to.name && <div>
            <h2 className="document-label">To</h2>
            <p className="document-meta__name">{sheet.to.name}</p>
            {sheet.to.lines.map((line) => (
              <p key={line.label} title={line.label}>
                {line.value}
              </p>
            ))}
          </div>}
          <dl className="document-facts">
            {sheet.facts.map((fact) => (
              <div key={fact.label}>
                <dt className="document-label">{fact.label}</dt>
                <dd>{format(fact.type, fact.value)}</dd>
              </div>
            ))}
          </dl>
        </section>
        {sheet.columns.length > 0 && <table className="document-lines">
          <thead>
            <tr>
              {sheet.columns.map((column) => (
                <th key={column.name} className={cn(isNumericType(column.type) && 'document-number')}>
                  {column.label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sheet.rows.map((row, index) => (
              <tr key={index}>
                {sheet.columns.map((column) => (
                  <td key={column.name} className={cn(isNumericType(column.type) && 'document-number')}>
                    {format(column.type, row[column.name])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>}
        <dl className="document-totals">
          {sheet.totals.map((total) => (
            <div key={total.label}>
              <dt>{total.label}</dt>
              <dd>{format(total.type, total.value)}</dd>
            </div>
          ))}
        </dl>
        {Boolean(sheet.pay_to?.length) && (
          <section className="document-pay">
            <h2 className="document-label">Pay to</h2>
            {sheet.pay_to!.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </section>
        )}
        {sheet.note && <p className="document-note">{sheet.note}</p>}
        {sheet.stamp && <Stamp {...sheet.stamp} />}
        {sheet.signature && <p className="document-signature">{sheet.signature}</p>}
      </article>
    </div>
  )
}

/** One inch square, version 2 (25×25) where the number fits, which is what FBR asks of an invoice's code. */
function Stamp({ label, code }: { label: string; code: string }) {
  const [image, setImage] = useState('')
  useEffect(() => {
    const options = { margin: 0, width: 192, errorCorrectionLevel: 'L' as const }
    QRCode.toDataURL(code, { ...options, version: 2 })
      .catch(() => QRCode.toDataURL(code, options))
      .then(setImage)
      .catch(() => setImage(''))
  }, [code])
  return (
    <section className="document-stamp">
      {image && <img src={image} alt={`QR code of ${label} ${code}`} />}
      <div>
        <h2 className="document-label">{label}</h2>
        <p className="document-stamp__code">{code}</p>
      </div>
    </section>
  )
}

function format(type: FieldType, value: string | number | null): string {
  if (value == null || value === '') return '—'
  const text = String(value)
  if (type === 'currency') return formatMoney(text)
  if (type === 'date') return formatDate(text)
  if (type === 'datetime') return formatDateTime(text)
  // A quantity prints as it was meant: "1", "2.5", never "1.000".
  if (type === 'decimal') {
    const trimmed = text.replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
    return formatDecimal(trimmed, trimmed.split('.')[1]?.length ?? 0)
  }
  return text
}
