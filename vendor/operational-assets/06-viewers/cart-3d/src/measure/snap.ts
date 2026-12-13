import { Mesh, Object3D, Vector3 } from 'three'

/**
 * Snap targets for a box: its 8 corners, 12 edge midpoints and 6 face centres —
 * every point of the 3×3×3 lattice except the dead centre.
 */
const LATTICE = [0, 0.5, 1] as const

const cache = new WeakMap<Mesh, Vector3[]>()

function candidatesFor(mesh: Mesh): Vector3[] {
  const cached = cache.get(mesh)
  if (cached) return cached

  const geometry = mesh.geometry
  if (!geometry.boundingBox) geometry.computeBoundingBox()
  const box = geometry.boundingBox
  if (!box) return []

  const points: Vector3[] = []
  for (const tx of LATTICE) {
    for (const ty of LATTICE) {
      for (const tz of LATTICE) {
        if (tx === 0.5 && ty === 0.5 && tz === 0.5) continue
        points.push(
          new Vector3(
            box.min.x + (box.max.x - box.min.x) * tx,
            box.min.y + (box.max.y - box.min.y) * ty,
            box.min.z + (box.max.z - box.min.z) * tz,
          ).applyMatrix4(mesh.matrixWorld),
        )
      }
    }
  }

  cache.set(mesh, points)
  return points
}

/**
 * Nearest snap target to `point` across every measurable mesh under `root`.
 * Searching the whole model — not just the mesh the ray hit — means a corner
 * behind a ghosted face is still reachable.
 */
export function nearestSnap(root: Object3D, point: Vector3, threshold: number) {
  let best: Vector3 | null = null
  let bestDistance = threshold

  root.traverse((object) => {
    const mesh = object as Mesh
    if (!mesh.isMesh || mesh.userData.noSnap) return
    for (const candidate of candidatesFor(mesh)) {
      const d = candidate.distanceTo(point)
      if (d < bestDistance) {
        bestDistance = d
        best = candidate
      }
    }
  })

  return best as Vector3 | null
}
