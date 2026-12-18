import { useEffect, useState } from 'react'
import { Link } from '@/lib/Link'
import { RecordRef } from '@/records'
import { fetchWaiting, type WaitingGroup } from './waiting'

/**
 * The steps that are yours to take, across every module, from the workflow
 * declarations: approvals you may give, drafts you may post. Nothing shows
 * when nothing waits: an empty to-do list is not news.
 */
export function WaitingForYou() {
  const [groups, setGroups] = useState<WaitingGroup[] | null>(null)

  useEffect(() => {
    let cancelled = false
    fetchWaiting()
      .then((next) => !cancelled && setGroups(next))
      .catch(() => !cancelled && setGroups([]))
    return () => {
      cancelled = true
    }
  }, [])

  if (!groups?.length) return null
  const total = groups.reduce((sum, g) => sum + g.count, 0)

  return (
    <section className="waiting" aria-labelledby="waiting-title">
      <h2 id="waiting-title" className="waiting__title">
        Waiting for you <span className="waiting__total">{total}</span>
      </h2>
      <ul className="waiting__list">
        {groups.map((group) => (
          <li key={`${group.app_label}.${group.model}.${group.action}`} className="waiting__row">
            <span className="waiting__count">{group.count}</span>
            <span className="waiting__what">
              {group.action} <span className="waiting__muted">· {group.label}</span>
            </span>
            <span className="waiting__records">
              {group.records.slice(0, 3).map((record, index) => (
                <span key={record.id}>
                  {index > 0 && <span className="waiting__muted"> · </span>}
                  <RecordRef model={{ app_label: group.app_label, model: group.model }} id={record.id} className="waiting__record">
                    {record.display}
                  </RecordRef>
                </span>
              ))}
              {group.count > 3 && <span className="waiting__muted"> and {group.count - 3} more</span>}
            </span>
            <Link to={`/${group.app_label}/${group.model}`} className="waiting__all">
              Open list
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}
