import type { ReactNode } from 'react'
import { Check } from 'lucide-react'
import { Amount } from '@/fields/decimal/DecimalField'
import { organisation } from '@/lib/organisation'
import { cn } from '@/lib/utils'
import type { Example } from './bill'

/** Not known yet: a quiet bar where the answer will go, warmer while its question is on screen. */
const Bar = ({ width, asked }: { width: number; asked?: boolean }) => (
  <i className={cn('bill__bar', asked && 'bill__bar--asked')} style={{ width }} />
)

/** An answer in its place: muted while it is typed, and it lands once it is added. */
const Known = ({ draft, children }: { draft?: boolean; children: string }) => (
  <span key={draft ? 'draft' : children} className={draft ? 'bill__draft' : 'bill__known'}>
    {children}
  </span>
)

function Money({ value }: { value: string }) {
  const { currency } = organisation()
  return <Amount value={value} places={currency.decimal_places} symbol={currency.symbol} />
}

/**
 * What it all leads to: a bill with their name at the top, filling in with
 * their own answers as they give them. A picture of theirs, not a form, so it
 * is out of reach of the keyboard and of screen readers.
 */
export function ExampleBill({ company, bill, note }: { company: string; bill: Example; note: ReactNode }) {
  const { from, line, asked } = bill
  const detail = line?.price && line.unit ? (
    <>
      {line.quantity} at <Money value={line.price} /> per {line.unit}
    </>
  ) : (
    line?.detail
  )
  return (
    <div className="bill" aria-hidden inert>
      <div className="bill__paper">
        <div className="bill__part">
          <div className="bill__row">
            <span className="bill__company">{company || <Bar width={150} asked />}</span>
            <span className="bill__label">Example bill</span>
          </div>
          <div className="bill__detail">
            {from ? (
              <Known draft={from.draft}>{[from.name, from.detail].filter(Boolean).join(', ')}</Known>
            ) : (
              <Bar width={110} asked={asked === 'from'} />
            )}
          </div>
        </div>

        <div className="bill__part">
          <div className="bill__row">
            <span className="bill__label">For</span>
            {bill.for ? <Known draft={bill.for.draft}>{bill.for.name}</Known> : <Bar width={120} asked={asked === 'for'} />}
          </div>
          <div className="bill__row">
            <span className="bill__label">Served by</span>
            {bill.by ? <Known draft={bill.by.draft}>{bill.by.name}</Known> : <Bar width={84} asked={asked === 'by'} />}
          </div>
        </div>

        <div className="bill__part">
          <div className="bill__row">
            <span className="bill__line">
              {line ? <Known draft={line.draft}>{line.name}</Known> : <Bar width={130} asked={asked === 'line'} />}
            </span>
            <span className={cn('bill__amount', line?.draft && 'bill__draft')}>
              {line?.total ? <Money value={line.total} /> : <Bar width={64} asked={asked === 'line'} />}
            </span>
          </div>
          {/* Kept open while its price is still to come, so the bill doesn't jump. */}
          {(detail || !line?.price) && (
            <div className="bill__detail">{detail ?? (!line && <Bar width={90} asked={asked === 'line'} />)}</div>
          )}
        </div>

        <div className="bill__part">
          <div className="bill__row bill__total">
            <span>Total</span>
            <span className={cn('bill__amount', line?.draft && 'bill__draft')}>
              {line?.total ? <Money value={line.total} /> : <Bar width={84} />}
            </span>
          </div>
        </div>
      </div>
      <p className="bill__note">
        {note && (
          <span>
            <Check aria-hidden />
            {note}
          </span>
        )}
      </p>
    </div>
  )
}
