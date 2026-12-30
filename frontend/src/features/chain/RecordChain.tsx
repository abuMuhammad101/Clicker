import { ChevronRight } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { apiGet } from '@/lib/api'
import { RecordRef } from '@/records/RecordRef'
import './chain.css'

export interface ChainStep {
  records: { app_label: string; model: string; id: number; kind: string; label: string }[]
  /** Records at this step beyond the ones named. */
  more: number
  /** The step holding the record being read. */
  current?: boolean
}

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

/** The steps as a line: earliest first, the record in hand marked and not a link. */
export function ChainLine({ steps }: { steps: ChainStep[] }) {
  return (
    <nav className="record-chain" aria-label="Linked records">
      <ol>
        {steps.map((step, index) => (
          <Fragment key={index}>
            {index > 0 && (
              <li className="record-chain__arrow" aria-hidden>
                <ChevronRight className="size-3.5" />
              </li>
            )}
            <li className="record-chain__step">
              {step.records.map((record) => {
                const text = (
                  <>
                    <span className="record-chain__kind">{sentence(record.kind)}</span>
                    <span className="record-chain__label">{record.label}</span>
                  </>
                )
                return step.current ? (
                  <span key={record.id} className="record-chain__item record-chain__item--current" aria-current="true">
                    {text}
                  </span>
                ) : (
                  <RecordRef
                    key={`${record.model}.${record.id}`}
                    model={{ app_label: record.app_label, model: record.model }}
                    id={record.id}
                    className="record-chain__item"
                  >
                    {text}
                  </RecordRef>
                )
              })}
              {step.more > 0 && <span className="record-chain__more">+{step.more} more</span>}
            </li>
          </Fragment>
        ))}
      </ol>
    </nav>
  )
}

/**
 * What this record was made from and what it led to, as the server says this
 * reader may see it. Nothing linked, or an answer that didn't come, draws
 * nothing: the record reads the same without it.
 */
export function RecordChain({ appLabel, model, id }: { appLabel: string; model: string; id: number | string }) {
  const [steps, setSteps] = useState<ChainStep[]>([])

  useEffect(() => {
    let cancelled = false
    apiGet<{ steps: ChainStep[] }>(`/data/${appLabel}/${model}/${id}/chain/`)
      .then((answer) => !cancelled && setSteps(answer.steps))
      .catch(() => !cancelled && setSteps([]))
    return () => {
      cancelled = true
    }
  }, [appLabel, model, id])

  return steps.length > 0 ? <ChainLine steps={steps} /> : null
}
