import { Grid } from '@react-three/drei'

/** Measured floor: 10 cm cells, 50 cm sections. */
export function Ground() {
  return (
    <Grid
      args={[24, 24]}
      cellSize={0.1}
      cellThickness={0.5}
      cellColor="#262a31"
      sectionSize={0.5}
      sectionThickness={1}
      sectionColor="#3d434c"
      fadeDistance={16}
      fadeStrength={1.2}
      infiniteGrid
      position={[0, 0, 0]}
    />
  )
}
