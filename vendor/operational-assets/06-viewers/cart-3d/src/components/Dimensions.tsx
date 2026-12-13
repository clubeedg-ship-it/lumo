import { Line } from '@react-three/drei'
import { cmTriple } from '@/config/units'
import { bayLayout, useDoc } from '@/state/doc'

type Points = readonly (readonly [number, number, number])[]

function Guide({ points, color = '#4d545e' }: { points: Points; color?: string }) {
  return (
    <Line
      points={points.map((p) => cmTriple(p))}
      color={color}
      lineWidth={1}
      dashed
      dashSize={0.045}
      gapSize={0.035}
    />
  )
}

const OUT = 12
const TICK = 5

/** Unlabelled survey lines: envelope plus a tick at every module joint. */
export function Dimensions() {
  const frame = useDoc((s) => s.frame)
  const layout = bayLayout(frame)

  const halfLength = layout.length / 2
  const halfDepth = frame.frameDepth / 2
  const z = halfDepth + OUT
  const x = halfLength + OUT

  return (
    <group>
      <Guide points={[[-halfLength, 0, z], [halfLength, 0, z]]} />
      <Guide points={[[x, 0, -halfDepth], [x, 0, halfDepth]]} />
      <Guide points={[[-x, 0, z], [-x, layout.deck, z]]} />
      {layout.joints.map((jx) => (
        <Guide key={jx} points={[[jx, 0, z], [jx, 0, z - TICK]]} color="#3a404a" />
      ))}
    </group>
  )
}
