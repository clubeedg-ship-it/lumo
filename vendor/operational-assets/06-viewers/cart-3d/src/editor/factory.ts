import type { BoxElement, Element, TubeElement, Vec3 } from '@/state/doc'
import type { DropKind } from '@/state/tools'

const TONES = ['#8fb4ff', '#ffb27a', '#8fe0b4', '#d5a6f5', '#f5d98f'] as const

let counter = 0
const tone = () => TONES[counter++ % TONES.length]!

const DEFAULTS = {
  box: { size: [30, 30, 30] as Vec3 },
  tube: { diameter: 5, length: 40 },
} as const

/** A new element, sitting on top of whatever surface it was dropped onto. */
export function createDropped(kind: DropKind, surface: Vec3, index: number): Element {
  const id = crypto.randomUUID()
  const color = tone()

  if (kind === 'box') {
    const size = [...DEFAULTS.box.size] as Vec3
    const box: BoxElement = {
      id,
      kind: 'box',
      name: `Box ${index}`,
      color,
      size,
      position: [surface[0], surface[1] + size[1] / 2, surface[2]],
      rotation: [0, 0, 0],
    }
    return box
  }

  const tube: TubeElement = {
    id,
    kind: 'tube',
    name: `Tube ${index}`,
    color,
    diameter: DEFAULTS.tube.diameter,
    length: DEFAULTS.tube.length,
    position: [surface[0], surface[1] + DEFAULTS.tube.length / 2, surface[2]],
    rotation: [0, 0, 0],
  }
  return tube
}

export function createRun(points: Vec3[], diameter: number, bend: number, index: number): Element {
  return {
    id: crypto.randomUUID(),
    kind: 'run',
    name: `Run ${index}`,
    color: '#6fd4ff',
    diameter,
    bend,
    points,
    position: [0, 0, 0],
    rotation: [0, 0, 0],
  }
}
