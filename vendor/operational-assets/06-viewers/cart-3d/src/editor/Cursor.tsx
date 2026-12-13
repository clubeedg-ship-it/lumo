import { cm } from '@/config/units'
import type { Vec3 } from '@/state/doc'

const toScene = (p: Vec3): [number, number, number] => [cm(p[0]), cm(p[1]), cm(p[2])]

/** Hover / anchor pip. Always drawn on top so it never hides inside geometry. */
export function Cursor({ at, colour, big = false }: { at: Vec3; colour: string; big?: boolean }) {
  return (
    <mesh position={toScene(at)} renderOrder={10} raycast={() => null} userData={{ ghost: true, noSnap: true }}>
      <sphereGeometry args={[cm(big ? 1.3 : 0.8), 14, 14]} />
      <meshBasicMaterial color={colour} depthTest={false} />
    </mesh>
  )
}
