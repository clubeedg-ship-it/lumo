import { Html, Line } from '@react-three/drei'
import { cm } from '@/config/units'
import { delta, distance, type Pt } from '@/state/measure'

const toScene = (p: Pt): [number, number, number] => [cm(p[0]), cm(p[1]), cm(p[2])]
const round = (v: number) => Math.round(v * 10) / 10

/** One measurement: the span, its axis components, and a fixed-size tag. */
export function Readout({ a, b, live = false }: { a: Pt; b: Pt; live?: boolean }) {
  const d = delta(a, b)
  const length = distance(a, b)
  const mid: [number, number, number] = [
    cm((a[0] + b[0]) / 2),
    cm((a[1] + b[1]) / 2),
    cm((a[2] + b[2]) / 2),
  ]

  const colour = live ? '#ffd24a' : '#e8eaee'

  return (
    <group>
      <Line
        points={[toScene(a), toScene(b)]}
        color={colour}
        lineWidth={1.5}
        dashed={live}
        dashSize={0.03}
        gapSize={0.02}
        depthTest={false}
        renderOrder={9}
      />
      <Html position={mid} center zIndexRange={[20, 0]} style={{ pointerEvents: 'none' }}>
        <span className={live ? 'tape tape-live' : 'tape'}>
          {round(length)}
          <em>
            {round(Math.abs(d[0]))}·{round(Math.abs(d[2]))}·{round(Math.abs(d[1]))}
          </em>
        </span>
      </Html>
    </group>
  )
}
