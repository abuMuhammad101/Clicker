import { useState } from 'react'
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { RecordRef } from '@/records/RecordRef'
import type { TransitionGate } from '@/types/record'
import './GateDialog.css'

const REASON_MIN = 5

/**
 * What stands between a person and one click: what is missing, each with a way to the record to fix, and a
 * reason for going ahead anyway when they may. Also the plain "why?" a step like Cancel always asks.
 * Props in, events out: it never calls the API and never says which model it is for.
 */
export function GateDialog({
  gate,
  title,
  action,
  consequence,
  onRun,
  onClose,
}: {
  gate: TransitionGate
  title: string
  /** The step's own label, for its button. */
  action: string
  consequence?: string
  onRun: (reason: string) => void
  onClose: () => void
}) {
  const [reason, setReason] = useState('')
  const missing = gate.problems.length > 0
  const ready = reason.trim().length >= REASON_MIN

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>
            {missing
              ? gate.allowed
                ? 'This doesn’t add up yet. Fix it, or go ahead as an exception.'
                : 'This doesn’t add up yet. Fix it, or ask someone who can allow an exception.'
              : consequence}
          </AlertDialogDescription>
        </AlertDialogHeader>

        {missing && (
          <ul className="gate-problems">
            {gate.problems.map((problem) => (
              <li key={problem.text} className="gate-problem">
                <span>{problem.text}</span>
                {problem.record && (
                  <RecordRef
                    model={{ app_label: problem.record.app_label, model: problem.record.model }}
                    id={problem.record.id}
                    surface="peek"
                    onClick={onClose}
                    className="gate-problem__fix"
                  >
                    Open it
                  </RecordRef>
                )}
              </li>
            ))}
          </ul>
        )}

        {gate.allowed && (
          <label className="gate-reason">
            <span>{missing ? 'Why go ahead?' : 'Why?'}</span>
            <Textarea
              value={reason}
              maxLength={200}
              rows={2}
              placeholder="Kept on the activity trail"
              onChange={(event) => setReason(event.target.value)}
            />
          </label>
        )}

        <AlertDialogFooter>
          <AlertDialogCancel>Go back</AlertDialogCancel>
          {gate.allowed && (
            <Button type="button" disabled={!ready} onClick={() => onRun(reason.trim())}>
              {missing ? `${action} anyway` : action}
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
