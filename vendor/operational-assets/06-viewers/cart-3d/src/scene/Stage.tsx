import { Suspense, type ReactNode } from 'react'
import { Canvas } from '@react-three/fiber'
import { OrbitControls } from '@react-three/drei'
import { PALETTE } from '@/config/palette'
import { Ground } from '@/scene/Ground'

const TARGET = [0, 0.55, 0] as const

/**
 * Renderer shell. Deliberately flat: no shadows, no environment map,
 * no tone mapping — faces are shaded only enough to read the form.
 */
export function Stage({ children }: { children: ReactNode }) {
  return (
    <Canvas
      dpr={[1, 2]}
      camera={{ position: [2.4, 1.7, 2.8], fov: 40, near: 0.05, far: 60 }}
      gl={{ antialias: true }}
      flat
    >
      <color attach="background" args={[PALETTE.background]} />
      <ambientLight intensity={1.6} />
      <hemisphereLight args={['#ffffff', '#3a3f47', 1.1]} />
      <directionalLight position={[3, 5, 4]} intensity={0.9} />
      <directionalLight position={[-4, 2, -3]} intensity={0.4} />
      <Ground />
      <Suspense fallback={null}>{children}</Suspense>
      <OrbitControls
        makeDefault
        target={[...TARGET]}
        minDistance={0.8}
        maxDistance={14}
        maxPolarAngle={Math.PI / 2 - 0.03}
        enableDamping
      />
    </Canvas>
  )
}
