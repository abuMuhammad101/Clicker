/** Where everything on the company map sits. Pure geometry: it knows circles and words, not records. */

export interface OrbitSpec {
  /** The words on the orbit's own label, at twelve o'clock. */
  label: string
  /** The words under each thing on it, in order. */
  names: string[]
  /** Read clockwise from the top (steps in order), instead of placed where there is room. */
  ordered?: boolean
  /** Which circle it takes, counted from the centre; its own place in the list unless said. */
  slot?: number
}
export interface Point {
  x: number
  y: number
  angle: number
  radius: number
}
export interface Placed {
  radius: number
  points: Point[]
}

export const MAP_WIDTH = 760
export const MAP_HEIGHT = 736
const INNER = 112
const OUTER = 316
/** The empty orbits still to come are drawn too, so the map never changes size while it fills. */
export const ORBITS_DRAWN = 4
export const LABEL_WIDTH = 116
const TOP = -Math.PI / 2
const OFFSETS = 72

interface Box {
  x: number
  y: number
  w: number
  h: number
}

export const slotOf = (orbit: { slot?: number }, index: number) => orbit.slot ?? index
export const orbitCount = (orbits: { slot?: number }[]) => Math.max(ORBITS_DRAWN, ...orbits.map((orbit, i) => slotOf(orbit, i) + 1))
export const radiusOf = (index: number, count: number) => INNER + (index * (OUTER - INNER)) / Math.max(1, count - 1)
/** How many things an orbit holds before the rest become one "+n". */
export const roomOn = (radius: number) => Math.max(4, Math.floor((2 * Math.PI * radius * 0.84) / (LABEL_WIDTH + 8)))

const at = (radius: number, angle: number): Point => ({ x: radius * Math.cos(angle), y: radius * Math.sin(angle), angle, radius })
const nodeBox = (p: Point, name: string): Box => ({ x: p.x, y: p.y + 14, w: Math.max(80, Math.min(LABEL_WIDTH, name.length * 7) + 8), h: 72 })
const overlap = (a: Box, b: Box) =>
  Math.max(0, (a.w + b.w) / 2 - Math.abs(a.x - b.x)) * Math.max(0, (a.h + b.h) / 2 - Math.abs(a.y - b.y))

/**
 * Each orbit spreads its things evenly, then turns until its words clear
 * everything already placed inside it. Inner orbits are settled first, so
 * what the owner has already seen stays where it was.
 */
export function placeOrbits(orbits: OrbitSpec[]): Placed[] {
  const count = orbitCount(orbits)
  const taken: Box[] = orbits.map((orbit, i) => ({ x: 0, y: -radiusOf(slotOf(orbit, i), count), w: orbit.label.length * 6.5 + 40, h: 30 }))
  let before = 0
  return orbits.map((orbit, i) => {
    const radius = radiusOf(slotOf(orbit, i), count)
    const n = orbit.names.length
    let best: Point[] = []
    let least = Infinity
    // Ordered things start just past the label; the others may start anywhere.
    for (let k = 0; k < (orbit.ordered ? 1 : OFFSETS); k++) {
      const turn = orbit.ordered ? 0 : (k / OFFSETS) * ((2 * Math.PI) / Math.max(1, n))
      const points = orbit.names.map((_, j) =>
        at(radius, orbit.ordered ? TOP + ((j + 1) * 2 * Math.PI) / (n + 1) : TOP + turn + (j * 2 * Math.PI) / n),
      )
      const boxes = points.map((p, j) => nodeBox(p, orbit.names[j]))
      const clash = boxes.reduce(
        (sum, box, j) =>
          sum + taken.reduce((s, other) => s + overlap(box, other), 0) + boxes.slice(j + 1).reduce((s, other) => s + overlap(box, other), 0),
        0,
      )
      // With nothing in the way, turn away from where the last orbit began: a map, not a column.
      const apart = points.length ? 1 - Math.cos(points[0].angle - before - 2.4) : 0
      const cost = clash + apart
      if (cost < least) {
        least = cost
        best = points
      }
    }
    best.forEach((p, j) => taken.push(nodeBox(p, orbit.names[j])))
    if (best.length) before = best[0].angle
    return { radius, points: best }
  })
}

/** A line that swings round the centre from one orbit to another, never through it. */
export function swing(from: Point, to: Point): string {
  const turn = Math.atan2(Math.sin(to.angle - from.angle), Math.cos(to.angle - from.angle))
  const steps = 28
  const points = Array.from({ length: steps + 1 }, (_, i) => {
    const t = i / steps
    const p = at(from.radius + (to.radius - from.radius) * t * t * (3 - 2 * t), from.angle + turn * t)
    return `${p.x.toFixed(1)} ${p.y.toFixed(1)}`
  })
  return `M${points.join('L')}`
}
