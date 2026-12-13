import { useRef, type ReactNode } from 'react'
import { Group, Mesh, Vector3 } from 'three'
import type { ThreeEvent } from '@react-three/fiber'
import { cm } from '@/config/units'
import { nearestSnap } from '@/measure/snap'
import { useMeasure, type Pt } from '@/state/measure'
import { useDoc } from '@/state/doc'
import { useTools } from '@/state/tools'
import type { Vec3 } from '@/state/doc'

const SNAP_CM = 6
const DRAG_PX = 4

const toCm = (v: Vector3): Vec3 => [v.x * 100, v.y * 100, v.z * 100]
const round = (v: number, step: number) => Math.round(v / step) * step

/**
 * The single pointer surface over the model. Resolves every hover to a point —
 * snapped to geometry when close, otherwise rounded to the grid — and routes
 * clicks to whichever tool is active.
 */
export function Workspace({ children }: { children: ReactNode }) {
  const group = useRef<Group>(null)
  const down = useRef<{ x: number; y: number } | null>(null)

  const { mode, snap, select } = useDoc()
  const measure = useMeasure()
  const tools = useTools()

  const resolve = (event: ThreeEvent<PointerEvent>) => {
    const hits = event.intersections.filter((i) => (i.object as Mesh).isMesh)
    const hit = hits.find((i) => !i.object.userData.ghost) ?? hits[0]
    if (!hit || !group.current) return null

    const snapped = nearestSnap(group.current, hit.point, cm(SNAP_CM))
    if (snapped) return { point: toCm(snapped), snapped: true }

    const raw = toCm(hit.point)
    return {
      point: [round(raw[0], snap), round(raw[1], snap), round(raw[2], snap)] as Vec3,
      snapped: false,
    }
  }

  const handleMove = (event: ThreeEvent<PointerEvent>) => {
    if (mode === 'select') return
    const result = resolve(event)
    if (!result) return
    if (mode === 'tape') measure.setHover(result.point as Pt, result.snapped)
    else tools.setRouteHover(result.point, result.snapped)
  }

  const handleUp = (event: ThreeEvent<PointerEvent>) => {
    if (!down.current) return
    const moved = Math.hypot(event.clientX - down.current.x, event.clientY - down.current.y)
    down.current = null
    if (moved > DRAG_PX || mode === 'select') return

    const result = resolve(event)
    if (!result) return
    if (mode === 'tape') measure.pick(result.point as Pt)
    else tools.addPoint(result.point)
  }

  return (
    <group
      ref={group}
      onPointerMove={handleMove}
      onPointerDown={(e) => {
        down.current = { x: e.clientX, y: e.clientY }
      }}
      onPointerUp={handleUp}
      onPointerMissed={() => {
        if (mode === 'select') select(null)
      }}
    >
      {children}
    </group>
  )
}
