import { useState } from 'react'
import { Bookmark, ChevronDown, Plus, Save } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { SavedView } from '@/lib/listQuery'
import { SaveViewDialog } from './ViewMenu'
import './ViewTabs.css'

/**
 * Keeps what changed on screen. It appears only when there is something to keep: the open view has been
 * changed, or the unsaved list has filters, a sort or a grouping. "Update" is offered for the person's own
 * view only; "Save as view…" always.
 */
export function SaveViewButton({
  plural,
  active,
  changed,
  onSave,
  onUpdate,
}: {
  plural: string
  active: SavedView | null
  changed: boolean
  onSave: (label: string, shared: boolean) => Promise<void>
  onUpdate: () => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const canUpdate = !!active?.editable && changed

  return (
    <>
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button type="button" className="save-view">
            <Bookmark className="save-view__icon" aria-hidden />
            Save view
            <ChevronDown className="save-view__chevron" aria-hidden />
          </button>
        </PopoverTrigger>
        <PopoverContent align="end" className="save-view__menu">
          {canUpdate && (
            <button
              type="button"
              className="save-view__item"
              onClick={() => {
                setOpen(false)
                void onUpdate()
              }}
            >
              <Save aria-hidden />
              <span>
                Update “{active.label}”
                <small>Replaces its filters, sort, grouping and columns</small>
              </span>
            </button>
          )}
          <button
            type="button"
            className="save-view__item"
            onClick={() => {
              setOpen(false)
              setSaving(true)
            }}
          >
            <Plus aria-hidden />
            <span>
              Save as view…
              <small>A new tab, yours or shared</small>
            </span>
          </button>
        </PopoverContent>
      </Popover>
      <SaveViewDialog
        open={saving}
        plural={plural}
        suggestion={active && changed ? `${active.label} (edited)` : ''}
        onClose={() => setSaving(false)}
        onSave={onSave}
      />
    </>
  )
}
