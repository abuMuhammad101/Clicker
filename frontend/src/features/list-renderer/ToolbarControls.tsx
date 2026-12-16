import { ArrowDown, ArrowUp, ArrowUpDown, Check, Group, X } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'

/**
 * The toolbar's labelled controls (Filter's neighbours): Sort and Group. Quiet text buttons that turn
 * accent-tinted while they are doing something, and say what ("Sort: Client ↑", "Group: State").
 */

export function SortControl({
  options,
  sort,
  onSort,
}: {
  /** Columns the list can be sorted by, in the order shown. */
  options: { id: string; label: string }[]
  sort: { id: string; desc: boolean } | null
  onSort: (sort: { id: string; desc: boolean } | null) => void
}) {
  if (options.length === 0) return null
  const current = sort ? options.find((o) => o.id === sort.id) : null
  const Arrow = sort?.desc ? ArrowDown : ArrowUp
  return (
    <span className={cn('toolbar-split', current && 'toolbar-split--on')}>
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" className={cn('toolbar-control', current && 'toolbar-control--on')}>
          <ArrowUpDown aria-hidden />
          {current ? (
            <span>
              Sort: {current.label}
              <Arrow className="toolbar-control__arrow" aria-label={sort?.desc ? 'descending' : 'ascending'} />
            </span>
          ) : (
            'Sort'
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="list-columns">
        <p className="list-columns__title">Sort by</p>
        <ul className="list-columns__list">
          {options.map((option) => {
            const on = sort?.id === option.id
            return (
              <li key={option.id}>
                <button
                  type="button"
                  className="list-columns__item list-group-option"
                  aria-pressed={on}
                  // A second click on the sorted column turns it around.
                  onClick={() => onSort({ id: option.id, desc: on ? !sort?.desc : false })}
                >
                  <Check className={cn('list-group-option__check', !on && 'invisible')} aria-hidden />
                  <span className="flex-1">{option.label}</span>
                  {on && (sort?.desc ? <ArrowDown className="size-3.5" aria-hidden /> : <ArrowUp className="size-3.5" aria-hidden />)}
                </button>
              </li>
            )
          })}
        </ul>
        {sort && (
          <button type="button" className="list-columns__reset" onClick={() => onSort(null)}>
            <X className="size-3.5" aria-hidden />
            Clear sort
          </button>
        )}
      </PopoverContent>
    </Popover>
    {current && (
      <button type="button" className="toolbar-split__clear" onClick={() => onSort(null)} aria-label="Clear sort" title="Clear sort">
        <X aria-hidden />
      </button>
    )}
    </span>
  )
}

export function GroupControl({
  options,
  groupBy,
  onGroupBy,
}: {
  options: { id: string; label: string }[]
  groupBy: string | null
  onGroupBy: (field: string | null) => void
}) {
  if (options.length === 0) return null
  const current = groupBy ? options.find((o) => o.id === groupBy) : null
  return (
    <span className={cn('toolbar-split', current && 'toolbar-split--on')}>
    <Popover>
      <PopoverTrigger asChild>
        <button type="button" className={cn('toolbar-control', current && 'toolbar-control--on')} aria-pressed={!!groupBy}>
          <Group aria-hidden />
          {current ? `Group: ${current.label}` : 'Group'}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="list-columns">
        <p className="list-columns__title">Group by</p>
        <ul className="list-columns__list">
          {[{ id: '', label: 'No grouping' }, ...options].map((option) => {
            const on = (groupBy ?? '') === option.id
            return (
              <li key={option.id || 'none'}>
                <button
                  type="button"
                  className="list-columns__item list-group-option"
                  aria-pressed={on}
                  onClick={() => onGroupBy(option.id || null)}
                >
                  <Check className={cn('list-group-option__check', !on && 'invisible')} aria-hidden />
                  <span>{option.label}</span>
                </button>
              </li>
            )
          })}
        </ul>
      </PopoverContent>
    </Popover>
    {current && (
      <button type="button" className="toolbar-split__clear" onClick={() => onGroupBy(null)} aria-label="Clear grouping" title="Clear grouping">
        <X aria-hidden />
      </button>
    )}
    </span>
  )
}
