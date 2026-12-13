import { useMemo } from 'react'
import { TubeGeometry } from 'three'
import { Html, Line } from '@react-three/drei'
import { cm } from '@/config/units'
import { roundedPath, runLength, toScene } from '@/editor/geometry'
import { Cursor } from '@/editor/Cursor'
import { useDoc } from '@/state/doc'
import { useTools } from '@/state/tools'

const round = (v: number) => Math.round(v * 10) / 10

/** Live feedback while routing: the committed path, the rubber-band segment,
 *  and the running centreline length. */
export function RoutePreview() {
  const mode = useDoc((s) => s.mode)
  const { draft, routeHover, routeSnapped, diameter, bend } = useTools()

  const path = useMemo(() => {
    if (draft.length < 2) return null
    return new TubeGeometry(roundedPath(draft, bend), draft.length * 12, cm(diameter / 2), 10, false)
  }, [draft, bend, diameter])

  if (mode !== 'route') return null

  const preview = routeHover ? [...draft, routeHover] : draft
  const length = preview.length > 1 ? runLength(preview, bend) : 0

  return (
    <group>
      {path && (
        <mesh geometry={path} raycast={() => null} userData={{ ghost: true, noSnap: true }}>
          <meshStandardMaterial color="#6fd4ff" roughness={1} metalness={0} transparent opacity={0.7} />
        </mesh>
      )}

      {preview.length > 1 && (
        <Line
          points={preview.map((p) => toScene(p))}
          color="#6fd4ff"
          lineWidth={1}
          dashed
          dashSize={0.03}
          gapSize={0.02}
          depthTest={false}
          renderOrder={9}
        />
      )}

      {draft.map((p, i) => (
        <Cursor key={`${p.join()}-${i}`} at={p} colour="#6fd4ff" />
      ))}

      {routeHover && (
        <Cursor at={routeHover} colour={routeSnapped ? '#ffd24a' : '#7f8792'} big={routeSnapped} />
      )}

      {length > 0 && routeHover && (
        <Html position={toScene([routeHover[0], routeHover[1] + 14, routeHover[2]])} center zIndexRange={[20, 0]} style={{ pointerEvents: 'none' }}>
          <span className="tape tape-live">
            {round(length)}
            <em>run</em>
          </span>
        </Html>
      )}
    </group>
  )
}
