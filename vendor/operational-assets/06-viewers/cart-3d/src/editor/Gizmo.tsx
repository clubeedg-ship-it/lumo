import { useEffect, useState } from 'react'
import { MathUtils, Object3D } from 'three'
import { TransformControls } from '@react-three/drei'
import { useThree } from '@react-three/fiber'
import { cm } from '@/config/units'
import { useDoc, type Vec3 } from '@/state/doc'

const round = (v: number, step: number) => Math.round(v / step) * step

/**
 * Drag handles for the selected element. The gizmo moves the Object3D directly
 * while dragging and commits once on release, so a drag is a single undo step.
 */
export function Gizmo() {
  const scene = useThree((s) => s.scene)
  const { selected, mode, gizmo, snap, elements, update } = useDoc()
  const [target, setTarget] = useState<Object3D | null>(null)

  useEffect(() => {
    if (mode !== 'select' || !selected) {
      setTarget(null)
      return
    }
    setTarget(scene.getObjectByName(selected) ?? null)
  }, [scene, selected, mode, elements])

  if (!target || !selected) return null

  const commit = () => {
    const position: Vec3 = [
      round(target.position.x * 100, snap),
      round(target.position.y * 100, snap),
      round(target.position.z * 100, snap),
    ]
    const rotation: Vec3 = [
      Math.round(MathUtils.radToDeg(target.rotation.x)),
      Math.round(MathUtils.radToDeg(target.rotation.y)),
      Math.round(MathUtils.radToDeg(target.rotation.z)),
    ]
    update(selected, { position, rotation })
  }

  return (
    <TransformControls
      object={target}
      mode={gizmo}
      size={0.7}
      translationSnap={cm(snap)}
      rotationSnap={MathUtils.degToRad(15)}
      onMouseUp={commit}
    />
  )
}
