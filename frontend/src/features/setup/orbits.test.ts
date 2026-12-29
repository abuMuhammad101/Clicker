import { describe, expect, it } from 'vitest'
import { orbitCount, placeOrbits, radiusOf, swing, type OrbitSpec } from './orbits'

const shop: OrbitSpec[] = [
  { label: 'Branches 3', names: ['Saddar', 'Clifton', 'Warehouse'] },
  { label: 'Products 6', names: ['Ajwa dates', 'Pine nuts', 'Almonds', 'Cashews', 'Pistachios', 'Dried figs'] },
  { label: 'Team 4', names: ['Bilal', 'Ayesha', 'Imran', 'Sana'] },
  { label: 'Contacts 3', names: ['Bismillah Sweets', 'Al Noor Traders', 'City Mart'] },
]

describe('the company map', () => {
  it('puts everything on its own orbit', () => {
    placeOrbits(shop).forEach((orbit) =>
      orbit.points.forEach((p) => expect(Math.hypot(p.x, p.y)).toBeCloseTo(orbit.radius)),
    )
  })

  it('keeps every mark clear of every other', () => {
    const all = placeOrbits(shop).flatMap((orbit) => orbit.points)
    all.forEach((a, i) => all.slice(i + 1).forEach((b) => expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(44)))
  })

  it('leaves the inner orbits still when an outer one fills', () => {
    expect(placeOrbits(shop.slice(0, 2))).toEqual(placeOrbits(shop).slice(0, 2))
  })

  it('goes round the centre, never through it', () => {
    const [inner, outer] = placeOrbits(shop)
    const path = swing(inner.points[0], outer.points[3])
    const nearest = Math.min(...path.slice(1).split('L').map((p) => Math.hypot(...(p.split(' ').map(Number) as [number, number]))))
    expect(nearest).toBeGreaterThanOrEqual(radiusOf(0, orbitCount(shop)) - 1)
  })
})
