import { Block } from '@/components/Block'
import { bayLayout, useDoc } from '@/state/doc'

const TONES = ['#3d8bff', '#e0672b', '#2fae6b', '#b06cf0'] as const

/** The replaceable modules — locked, but re-proportioned live from the spec. */
export function ModuleBays() {
  const frame = useDoc((s) => s.frame)
  const { centres } = bayLayout(frame)

  return (
    <group>
      {centres.map((x, i) => (
        <Block
          key={x}
          size={[frame.moduleWidth, frame.moduleHeight, frame.moduleDepth]}
          at={[x, frame.clearance + frame.moduleHeight / 2, 0]}
          color={TONES[i % TONES.length]!}
          opacity={0.42}
          edge={TONES[i % TONES.length]!}
        />
      ))}
    </group>
  )
}
