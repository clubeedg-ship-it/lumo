import { useEffect } from 'react'
import { Mesh, Plane, Vector2, Vector3 } from 'three'
import { useThree } from '@react-three/fiber'
import { useDoc, type Vec3 } from '@/state/doc'
import { useTools } from '@/state/tools'
import { createDropped } from '@/editor/factory'

const GROUND = new Plane(new Vector3(0, 1, 0), 0)
const round = (v: number, step: number) => Math.round(v / step) * step

/**
 * Turns a palette drop into an element: raycasts the drop position against the
 * model, falls back to the ground plane, and lands the new part on that surface.
 */
export function DropController() {
  const { scene, camera, raycaster } = useThree()
  const pendingDrop = useTools((s) => s.pendingDrop)
  const clearDrop = useTools((s) => s.clearDrop)
  const add = useDoc((s) => s.add)
  const snap = useDoc((s) => s.snap)
  const count = useDoc((s) => s.elements.length)

  useEffect(() => {
    if (!pendingDrop) return

    raycaster.setFromCamera(new Vector2(pendingDrop.ndc[0], pendingDrop.ndc[1]), camera)
    const hits = raycaster
      .intersectObjects(scene.children, true)
      .filter((i) => (i.object as Mesh).isMesh && !i.object.userData.noSnap)
    const hit = hits.find((i) => !i.object.userData.ghost) ?? hits[0]

    const point = new Vector3()
    if (hit) point.copy(hit.point)
    else if (!raycaster.ray.intersectPlane(GROUND, point)) point.set(0, 0, 0)

    const surface: Vec3 = [
      round(point.x * 100, snap),
      round(point.y * 100, snap),
      round(point.z * 100, snap),
    ]

    add(createDropped(pendingDrop.kind, surface, count + 1))
    clearDrop()
  }, [pendingDrop, scene, camera, raycaster, add, clearDrop, snap, count])

  return null
}
