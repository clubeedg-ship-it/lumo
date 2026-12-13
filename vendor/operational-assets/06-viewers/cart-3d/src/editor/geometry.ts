import { CurvePath, LineCurve3, QuadraticBezierCurve3, Vector3 } from 'three'
import type { Vec3 } from '@/state/doc'
import { cm } from '@/config/units'

export const toScene = (p: Vec3): [number, number, number] => [cm(p[0]), cm(p[1]), cm(p[2])]

export const toVector = (p: Vec3) => new Vector3(cm(p[0]), cm(p[1]), cm(p[2]))

/**
 * Polyline with filleted corners, in scene units.
 * Each interior vertex is trimmed back by the bend radius and bridged with a
 * quadratic arc, so a run reads as bent pipe rather than a kinked hose.
 */
export function roundedPath(points: readonly Vec3[], bendCm: number) {
  const path = new CurvePath<Vector3>()
  const nodes = points.map(toVector)
  if (nodes.length < 2) return path

  const bend = cm(bendCm)
  let cursor = nodes[0]!.clone()

  for (let i = 1; i < nodes.length - 1; i += 1) {
    const corner = nodes[i]!
    const next = nodes[i + 1]!
    const incoming = new Vector3().subVectors(corner, cursor)
    const outgoing = new Vector3().subVectors(next, corner)
    if (incoming.lengthSq() === 0 || outgoing.lengthSq() === 0) continue

    const radius = Math.min(bend, incoming.length() / 2, outgoing.length() / 2)
    const start = corner.clone().addScaledVector(incoming.clone().normalize(), -radius)
    const end = corner.clone().addScaledVector(outgoing.clone().normalize(), radius)

    if (start.distanceTo(cursor) > 1e-5) path.add(new LineCurve3(cursor.clone(), start))
    if (radius > 1e-5) path.add(new QuadraticBezierCurve3(start, corner.clone(), end))
    cursor = end
  }

  const last = nodes.at(-1)!
  if (last.distanceTo(cursor) > 1e-5) path.add(new LineCurve3(cursor, last.clone()))
  return path
}

/** Total centreline length of a run, in cm — the number you cut hose to. */
export function runLength(points: readonly Vec3[], bendCm: number) {
  const path = roundedPath(points, bendCm)
  return path.curves.length ? path.getLength() * 100 : 0
}
