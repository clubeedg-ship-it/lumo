import { useMemo } from 'react'
import { MathUtils, TubeGeometry } from 'three'
import { Edges } from '@react-three/drei'
import { cm } from '@/config/units'
import { PALETTE } from '@/config/palette'
import { useDoc, type Element } from '@/state/doc'
import { roundedPath, toScene } from '@/editor/geometry'

const SELECTED_EDGE = '#ffd24a'

/** One authored element. Named by id so the gizmo can find it in the scene. */
export function ElementMesh({ element }: { element: Element }) {
  const selected = useDoc((s) => s.selected) === element.id
  const select = useDoc((s) => s.select)
  const mode = useDoc((s) => s.mode)

  const edge = selected ? SELECTED_EDGE : PALETTE.edge
  const rotation = element.rotation.map(MathUtils.degToRad) as [number, number, number]

  return (
    <group
      name={element.id}
      position={toScene(element.position)}
      rotation={rotation}
      onClick={(e) => {
        if (mode !== 'select') return
        e.stopPropagation()
        select(element.id)
      }}
    >
      <mesh userData={{ element: element.id }}>
        <Body element={element} />
        <meshStandardMaterial
          color={element.color}
          roughness={1}
          metalness={0}
          flatShading
          transparent
          opacity={selected ? 0.85 : 0.65}
        />
        <Edges color={edge} threshold={20} raycast={() => null} />
      </mesh>
    </group>
  )
}

function Body({ element }: { element: Element }) {
  const tube = useMemo(() => {
    if (element.kind !== 'run') return null
    const path = roundedPath(element.points, element.bend)
    if (!path.curves.length) return null
    return new TubeGeometry(path, Math.max(24, element.points.length * 12), cm(element.diameter / 2), 12, false)
  }, [element])

  if (element.kind === 'box') {
    return <boxGeometry args={[cm(element.size[0]), cm(element.size[1]), cm(element.size[2])]} />
  }

  if (element.kind === 'tube') {
    const r = cm(element.diameter / 2)
    return <cylinderGeometry args={[r, r, cm(element.length), 24]} />
  }

  return tube ? <primitive object={tube} attach="geometry" /> : null
}
