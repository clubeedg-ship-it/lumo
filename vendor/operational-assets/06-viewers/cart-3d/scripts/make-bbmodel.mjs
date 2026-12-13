/**
 * Generates model/cart.bbmodel from the same spec the viewer uses.
 * 1 Blockbench unit = 1 cm. Y is up. Origin sits at the centre of the
 * footprint, on the ground — identical to the R3F scene.
 *
 * This is the AI authoring channel: re-run it to regenerate the skeleton.
 * Once Otto edits the file in Blockbench, this becomes a reference, not a
 * source — regenerating would discard his work.
 */
import { writeFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'

// ---- spec (cm) — mirrors src/config/modules.ts + src/config/cart.ts ----
const MODULE = { width: 60, depth: 60, height: 75 }
const GAP = 2
const BAY_COUNT = 4
const LENGTH = BAY_COUNT * MODULE.width + (BAY_COUNT + 1) * GAP // 250
const DEPTH = 65
const CLEARANCE = 15
const BODY_HEIGHT = MODULE.height + GAP // 77
const DECK = 4
const BODY_TOP = CLEARANCE + BODY_HEIGHT // 92
const DECK_TOP = BODY_TOP + DECK // 96
const WHEEL = { size: CLEARANCE, width: 6, insetX: 30, insetZ: 12 }

const bayX = (i) => -LENGTH / 2 + GAP + MODULE.width / 2 + i * (MODULE.width + GAP)

const FACES = () =>
  Object.fromEntries(
    ['north', 'east', 'south', 'west', 'up', 'down'].map((f) => [
      f,
      { uv: [0, 0, 16, 16], texture: null },
    ]),
  )

const elements = []

/** Axis-aligned box from a centre point and a size, both in cm. */
function cube({ name, centre, size, color = 0, visibility = true }) {
  const [cx, cy, cz] = centre
  const [sx, sy, sz] = size
  const el = {
    name,
    color,
    visibility,
    locked: false,
    rescale: false,
    box_uv: false,
    type: 'cube',
    uuid: randomUUID(),
    from: [cx - sx / 2, cy - sy / 2, cz - sz / 2],
    to: [cx + sx / 2, cy + sy / 2, cz + sz / 2],
    origin: [cx, cy - sy / 2, cz],
    rotation: [0, 0, 0],
    faces: FACES(),
  }
  elements.push(el)
  return el.uuid
}

const group = (name, origin, children) => ({
  name,
  origin,
  rotation: [0, 0, 0],
  uuid: randomUUID(),
  export: true,
  isOpen: true,
  visibility: true,
  children,
})

// ---- structure ----
const envelope = cube({
  name: 'frame-envelope-REFERENCE',
  centre: [0, CLEARANCE + BODY_HEIGHT / 2, 0],
  size: [LENGTH, BODY_HEIGHT, DEPTH],
  color: 7,
  visibility: false, // hidden: it is the outer bound, not a part to build
})

const deck = cube({
  name: 'deck',
  centre: [0, BODY_TOP + DECK / 2, 0],
  size: [LENGTH, DECK, DEPTH],
  color: 7,
})

const wheelX = LENGTH / 2 - WHEEL.insetX
const wheelZ = DEPTH / 2 - WHEEL.insetZ
const wheels = [
  ['front-left', -1, 1],
  ['front-right', 1, 1],
  ['back-left', -1, -1],
  ['back-right', 1, -1],
].map(([label, sx, sz]) =>
  cube({
    name: `wheel-${label}`,
    centre: [sx * wheelX, WHEEL.size / 2, sz * wheelZ],
    size: [WHEEL.size, WHEEL.size, WHEEL.width],
    color: 6,
  }),
)

// ---- the four replaceable modules, each in its own group ----
const moduleGroups = Array.from({ length: BAY_COUNT }, (_, i) => {
  const x = bayX(i)
  const body = cube({
    name: `module-${i + 1}-body`,
    centre: [x, CLEARANCE + MODULE.height / 2, 0],
    size: [MODULE.width, MODULE.height, MODULE.depth],
    color: i % 8,
  })
  return group(`module-${i + 1}`, [x, CLEARANCE, 0], [body])
})

const outliner = [
  group('frame', [0, 0, 0], [
    envelope,
    deck,
    group('wheels', [0, 0, 0], wheels),
  ]),
  group('modules', [0, CLEARANCE, 0], moduleGroups),
]

const model = {
  meta: { format_version: '4.5', model_format: 'free', box_uv: false },
  name: 'cart',
  model_identifier: 'cart',
  visible_box: [1, 1, 0],
  resolution: { width: 16, height: 16 },
  elements,
  outliner,
  textures: [],
  animations: [],
}

writeFileSync(new URL('../model/cart.bbmodel', import.meta.url), JSON.stringify(model, null, 2))

console.log(`cart.bbmodel — ${elements.length} cubes`)
console.log(`  frame   ${LENGTH} x ${DEPTH} cm, deck top ${DECK_TOP} cm`)
console.log(`  modules ${BAY_COUNT} x ${MODULE.width}x${MODULE.depth}x${MODULE.height} at x ${Array.from({ length: BAY_COUNT }, (_, i) => bayX(i)).join(', ')}`)
console.log(`  check   ${BAY_COUNT} x ${MODULE.width} + ${BAY_COUNT + 1} x ${GAP} = ${LENGTH}`)
