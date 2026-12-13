import { DERIVED_LENGTH, GAP, MODULE } from '@/config/modules'

/**
 * Cart frame. Every value is CENTIMETRES.
 * X = length, Y = up, Z = depth (front +Z is the customer side).
 * Origin is the centre of the footprint, on the ground.
 */
export const CART = {
  /** 250 — derived from the module run, never typed by hand */
  length: DERIVED_LENGTH,
  depth: 65,
  /** ground → frame floor, where the modules stand */
  clearance: 15,
  /** frame body: one gap taller than a module */
  bodyHeight: MODULE.height + GAP,
  deckThickness: 4,
} as const

/** Derived heights in cm, so nothing recomputes them. */
export const LEVEL = {
  floor: CART.clearance,
  bodyCentre: CART.clearance + CART.bodyHeight / 2,
  bodyTop: CART.clearance + CART.bodyHeight,
  /** working surface — top face of the deck */
  deck: CART.clearance + CART.bodyHeight + CART.deckThickness,
} as const

/** Side clearance left over once a module is centred in the frame depth. */
export const SIDE_MARGIN = (CART.depth - MODULE.depth) / 2

export const WHEEL = {
  diameter: CART.clearance,
  width: 6,
  insetX: 30,
  insetZ: 12,
} as const

export const HALF = {
  length: CART.length / 2,
  depth: CART.depth / 2,
} as const
