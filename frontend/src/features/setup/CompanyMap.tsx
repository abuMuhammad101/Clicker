import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { initials } from '@/components/PersonMark'
import { cn } from '@/lib/utils'
import { ModelIcon } from '@/shell/ModelIcon'
import { MAP_HEIGHT, MAP_WIDTH, orbitCount, placeOrbits, radiusOf, roomOn, slotOf, swing, type Point } from './orbits'

export interface MapThing {
  key: string
  name: string
  /** One more fact about it, under its name. */
  detail?: ReactNode
  /** Being typed, not saved yet. */
  draft?: boolean
  /** Its place in an order, shown instead of its initials. */
  step?: number
}
export interface MapOrbit {
  key: string
  label: string
  icon: string | null
  count?: number
  /** The one the question is about. */
  at?: boolean
  things: MapThing[]
  ordered?: boolean
  /** Which circle it takes, counted from the centre. */
  slot?: number
}
/** Two things that belong together; `weight` (0 to 1) when how much matters. */
export interface MapLink {
  from: string
  to: string
  weight?: number
  /** Quieter: not what is being asked about now. */
  quiet?: boolean
}

/** Colour says which kind of thing it is, nothing else: green, amber and red stay out of it. */
export const hueOf = (index: number) => ({ '--hue': `var(--orbit-${(index % 4) + 1})` }) as CSSProperties

const CORE = 42
const RIM = 52

/**
 * The company as the owner is building it: their name at the centre, one
 * orbit for each kind of thing they have been asked about, and every real
 * thing they add in its own place on it. Lines join what belongs together (a
 * person and their branch, a product and the shelves it is on), thicker for
 * more. Orbits still to come are dashed and unnamed. It is a picture of the
 * answers: inert, and hidden from screen readers, who hear the same things
 * from the form.
 */
export function CompanyMap({
  company,
  about,
  orbits,
  links = [],
  segments = 0,
  progress = 0,
  note,
}: {
  company: string
  /** What the company runs on, in its own words. */
  about?: string
  orbits: MapOrbit[]
  links?: MapLink[]
  /** The steps their work moves through, as marks round the centre. */
  segments?: number
  /** 0 to 1 while Clicker is being set up. */
  progress?: number
  note?: string
}) {
  const stage = useRef<HTMLDivElement>(null)
  const [scale, setScale] = useState(1)
  useEffect(() => {
    const el = stage.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      setScale(Math.min(1.12, width / MAP_WIDTH, height / MAP_HEIGHT))
    })
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const count = orbitCount(orbits)
  // An orbit with more than it can hold keeps the newest and says how many more there are.
  const shown = orbits.map((orbit, i) => {
    const room = orbit.ordered ? Infinity : roomOn(radiusOf(slotOf(orbit, i), count))
    if (orbit.things.length <= room) return orbit
    const kept = orbit.things.slice(-(room - 1))
    return { ...orbit, things: [{ key: `${orbit.key}-more`, name: 'more', step: orbit.things.length - kept.length }, ...kept] }
  })
  const placed = placeOrbits(
    shown.map((orbit) => ({
      label: `${orbit.label} ${orbit.count ?? ''}`,
      names: orbit.things.map((thing) => thing.name),
      ordered: orbit.ordered,
      slot: orbit.slot,
    })),
  )
  const where = new Map<string, Point>()
  shown.forEach((orbit, i) => orbit.things.forEach((thing, j) => where.set(thing.key, placed[i].points[j])))
  const around = 2 * Math.PI * RIM

  return (
    <div ref={stage} className="map" aria-hidden inert>
      <div className="map__plane" style={{ transform: `scale(${scale})` }}>
        <svg className="map__lines" viewBox={`${-MAP_WIDTH / 2} ${-MAP_HEIGHT / 2} ${MAP_WIDTH} ${MAP_HEIGHT}`}>
          {Array.from({ length: count }, (_, i) => {
            const index = shown.findIndex((o, n) => slotOf(o, n) === i)
            const orbit = shown[index]
            return (
              <g key={i} style={hueOf(Math.max(0, index))}>
                {orbit?.at && <circle r={radiusOf(i, count)} className="map__glow" />}
                <circle
                  r={radiusOf(i, count)}
                  className={cn('map__orbit', orbit && 'map__orbit--known', orbit?.at && 'map__orbit--at')}
                />
              </g>
            )
          })}
          <circle
            r={RIM}
            className="map__rim"
            strokeDasharray={segments ? `${around / segments - 5} 5` : undefined}
            transform="rotate(-90)"
          />
          {progress > 0 && (
            <circle r={RIM} className="map__progress" strokeDasharray={around} strokeDashoffset={around * (1 - progress)} transform="rotate(-90)" />
          )}
          {links.map((link) => {
            const from = where.get(link.from)
            const to = where.get(link.to)
            if (!from || !to) return null
            return (
              <path
                key={`${link.from}>${link.to}`}
                d={swing(from, to)}
                className={cn('map__link', link.quiet && 'map__link--quiet')}
                style={{ strokeWidth: link.weight == null ? 1.25 : 1.5 + link.weight * 5 }}
              />
            )
          })}
        </svg>

        <div className="map__core">
          <span className="map__disc" style={{ width: CORE * 2, height: CORE * 2 }}>
            {initials(company) || company.slice(0, 1)}
          </span>
          <span className={cn('map__company', !company && 'map__company--empty')}>{company || 'Your company'}</span>
          {about && (
            <span className="map__about" key={about}>
              {about}
            </span>
          )}
        </div>

        {shown.map((orbit, i) => (
          <div key={orbit.key} style={hueOf(i)}>
            {orbit.things.map((thing, j) => {
              const p = placed[i].points[j]
              return (
                <div key={thing.key} className="map__thing" style={{ transform: `translate(${p.x}px, ${p.y}px)` }}>
                  <span className={cn('map__mark', thing.draft && 'map__mark--draft')}>
                    {thing.key.endsWith('-more') ? `+${thing.step}` : (thing.step ?? (initials(thing.name) || '·'))}
                  </span>
                  <span className={cn('map__name', thing.draft && 'map__name--draft')}>{thing.name}</span>
                  {thing.detail && <span className="map__detail">{thing.detail}</span>}
                </div>
              )
            })}
            <span
              className={cn('map__label', orbit.at && 'map__label--at')}
              style={{ transform: `translate(-50%, -50%) translateY(${-placed[i].radius}px)` }}
            >
              <ModelIcon name={orbit.icon} />
              {orbit.label}
              {Boolean(orbit.count) && <strong>{orbit.count}</strong>}
            </span>
          </div>
        ))}
      </div>
      {note && <p className="map__note">{note}</p>}
    </div>
  )
}
