import { WHEEL } from '@/config/cart'
import { PALETTE } from '@/config/palette'
import { Block } from '@/components/Block'
import { bayLayout, useDoc } from '@/state/doc'

const CORNERS = [
  [-1, -1],
  [-1, 1],
  [1, -1],
  [1, 1],
] as const

/** Frame envelope, deck plate and castors, all derived from the editable spec. */
export function Chassis() {
  const frame = useDoc((s) => s.frame)
  const layout = bayLayout(frame)

  const wheelX = layout.length / 2 - WHEEL.insetX
  const wheelZ = frame.frameDepth / 2 - WHEEL.insetZ

  return (
    <group>
      <Block
        size={[layout.length, layout.bodyHeight, frame.frameDepth]}
        at={[0, frame.clearance + layout.bodyHeight / 2, 0]}
        color={PALETTE.body}
        opacity={0.08}
        edge={PALETTE.edgeLight}
        ghost
      />

      <Block
        size={[layout.length, frame.deckThickness, frame.frameDepth]}
        at={[0, layout.bodyTop + frame.deckThickness / 2, 0]}
        color={PALETTE.deck}
      />

      {CORNERS.map(([sx, sz]) => (
        <Block
          key={`${sx}:${sz}`}
          size={[frame.clearance, frame.clearance, WHEEL.width]}
          at={[sx * wheelX, frame.clearance / 2, sz * wheelZ]}
          color={PALETTE.wheel}
        />
      ))}
    </group>
  )
}
