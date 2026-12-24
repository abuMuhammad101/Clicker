import { useState } from 'react'
import { ArrowUpRight, Check, ChevronsUpDown, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '@/components/ui/command'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { PersonMark } from '@/components/PersonMark'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { RecordRef } from '@/records'
import { FieldShell } from '../shared/FieldShell'
import { FORCE_FOCUS_CLASSES, type FieldProps, emptyPrompt } from '../shared/types'
import { useManyToOneSearch } from './useManyToOneSearch'

interface ManyToOneFieldProps extends FieldProps<number> {
  target: { app_label: string; model: string }
  domain?: Record<string, string>
  /** The current value's label. The field only ever holds an id — the
      label comes from wherever that id was resolved (the record's own
      data, or the last search result the user picked). */
  displayValue?: string | null
  /** Gallery-only: keeps the popover open so a state can be screenshotted. */
  forceOpen?: boolean
  /** The current value links to a record this user can't see. */
  restricted?: boolean
  /** The link is to a person (who requested it): shown by name, not as a link. */
  person?: boolean
  /** The link is to a record that is a person: still a link, led by their initials. */
  people?: boolean
}

export function ManyToOneField({
  name,
  label,
  value,
  displayValue,
  onChange,
  target,
  domain,
  required,
  disabled,
  readOnly,
  loading,
  error,
  helpText,
  placeholder,
  dirty,
  forceFocused,
  forceOpen,
  restricted,
  person,
  people,
}: ManyToOneFieldProps) {
  const [openState, setOpenState] = useState(false)
  const open = forceOpen ?? openState
  const [query, setQuery] = useState('')
  const { options, loading: searching } = useManyToOneSearch(target, domain, query, open)
  // The label of the option the user just picked. The parent only holds the
  // id, and its `displayValue` still describes the previous value until the
  // record is reloaded — so the pick's own label wins while it matches.
  const [picked, setPicked] = useState<{ value: number; label: string } | null>(null)
  const shownLabel = picked && picked.value === value ? picked.label : displayValue
  // A link the user can't see: the id stays, the name is withheld, and it's
  // shown as "Restricted", never as a link to follow.
  const isRestricted = restricted === true && !(picked && picked.value === value)

  if (loading) {
    return (
      <FieldShell label={label} required={required}>
        <Skeleton className="h-[var(--control-height)] w-full" />
      </FieldShell>
    )
  }

  return (
    <FieldShell
      label={label}
      htmlFor={name}
      required={required}
      error={error}
      helpText={helpText}
      readOnly={readOnly}
      dirty={dirty}
      readOnlyValue={
        isRestricted ? (
          <span className="restricted-value">Restricted</span>
        ) : shownLabel && value != null && person ? (
          <span className="person-name">
            <PersonMark name={shownLabel} />
            {shownLabel}
          </span>
        ) : shownLabel && value != null ? (
          <RecordRef
            model={target}
            id={value}
            surface="peek"
            className={cn('min-w-0 [overflow-wrap:anywhere] hover:underline', people && 'person-name')}
          >
            {people && <PersonMark name={shownLabel} />}
            {shownLabel}
          </RecordRef>
        ) : undefined
      }
    >
      <div className="flex items-center gap-[var(--space-2)]">
      <Popover open={open} onOpenChange={setOpenState}>
        <PopoverTrigger asChild>
          <Button
            id={name}
            type="button"
            variant="outline"
            role="combobox"
            aria-expanded={open}
            aria-invalid={!!error}
            disabled={disabled}
            className={cn(
              'h-[var(--control-height)] min-w-0 flex-1 justify-between font-normal text-[length:var(--text-base)]',
              !shownLabel && 'text-muted-foreground',
              forceFocused && FORCE_FOCUS_CLASSES,
            )}
          >
            <span className={cn('truncate', isRestricted && 'restricted-value')}>
              {isRestricted ? 'Restricted' : shownLabel || placeholder || emptyPrompt(label)}
            </span>
            <ChevronsUpDown className="size-4 shrink-0 opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent className="w-(--radix-popover-trigger-width) p-0" align="start">
          <Command shouldFilter={false}>
            <CommandInput placeholder="Search…" value={query} onValueChange={setQuery} />
            <CommandList>
              {searching ? (
                // The shape of the results to come, not a spinner over them.
                <div className="picker-skeleton" aria-busy="true" aria-label="Searching">
                  {[68, 52, 60].map((width) => (
                    <Skeleton key={width} className="h-3" style={{ width: `${width}%` }} />
                  ))}
                </div>
              ) : (
                <>
                  <CommandEmpty>No results.</CommandEmpty>
                  {/* An optional relation must be removable, not just
                      replaceable — otherwise a parent, once set, is set
                      forever. Required relations never offer it. */}
                  {value != null && !required && (
                    <CommandGroup>
                      <CommandItem
                        value="__clear__"
                        onSelect={() => {
                          onChange?.(null)
                          setPicked(null)
                          setOpenState(false)
                        }}
                        className="text-muted-foreground"
                      >
                        <X className="size-4" />
                        Clear
                      </CommandItem>
                    </CommandGroup>
                  )}
                  <CommandGroup>
                    {options.map((option) => (
                      <CommandItem
                        key={option.value}
                        value={String(option.value)}
                        onSelect={() => {
                          onChange?.(option.value)
                          setPicked(option)
                          setOpenState(false)
                        }}
                      >
                        <Check
                          className={cn('size-4', value === option.value ? 'opacity-100' : 'opacity-0')}
                        />
                        {option.label}
                      </CommandItem>
                    ))}
                  </CommandGroup>
                </>
              )}
            </CommandList>
            <div className="picker-hints" aria-hidden="true">
              <span>
                <kbd className="kbd">↑↓</kbd> navigate
              </span>
              <span>
                <kbd className="kbd">↵</kbd> select
              </span>
              <span>
                <kbd className="kbd">esc</kbd> close
              </span>
            </div>
          </Command>
        </PopoverContent>
      </Popover>
      {value != null && !isRestricted && (
        // The way into the related record. A RecordRef like every other one:
        // it asks for a peek, it doesn't navigate.
        <RecordRef
          model={target}
          id={value}
          surface="peek"
          aria-label={`Open ${shownLabel ?? 'record'}`}
          title={`Open ${shownLabel ?? 'record'}`}
          className="flex size-[var(--control-height)] flex-none items-center justify-center rounded-[var(--radius)] text-[color:var(--text-muted)] hover:bg-[color:var(--surface-hover)] hover:text-[color:var(--text)]"
        >
          <ArrowUpRight className="size-4" aria-hidden />
        </RecordRef>
      )}
      </div>
    </FieldShell>
  )
}
