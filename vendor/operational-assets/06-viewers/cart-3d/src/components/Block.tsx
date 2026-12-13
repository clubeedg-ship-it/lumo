import { Edges } from '@react-three/drei'
import { cmTriple } from '@/config/units'
import { PALETTE } from '@/config/palette'

type BlockProps = {
  /** cm — [length X, height Y, depth Z] */
  size: readonly [number, number, number]
  /** cm — centre point */
  at?: readonly [number, number, number]
  color?: string
  opacity?: number
  edge?: string
  /** ghosted volumes yield to whatever is behind them when picking */
  ghost?: boolean
}

/**
 * The only geometry primitive in the model. Flat shading, crisp outline,
 * centimetre input — conceptual massing, nothing else.
 */
export function Block({
  size,
  at = [0, 0, 0],
  color = PALETTE.item,
  opacity = 1,
  edge = PALETTE.edge,
  ghost = false,
}: BlockProps) {
  return (
    <mesh position={cmTriple(at)} userData={{ ghost }}>
      <boxGeometry args={cmTriple(size)} />
      <meshStandardMaterial
        color={color}
        roughness={1}
        metalness={0}
        flatShading
        transparent={opacity < 1}
        opacity={opacity}
        depthWrite={opacity === 1}
      />
      <Edges color={edge} threshold={15} raycast={() => null} />
    </mesh>
  )
}
