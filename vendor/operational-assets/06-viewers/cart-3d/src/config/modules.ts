/**
 * The cart is a frame holding four replaceable modules.
 * The MODULE is the unit of truth — the cart length is derived from it,
 * so the arithmetic can never drift out of sync. All CENTIMETRES.
 */
export const MODULE = {
  width: 60,
  depth: 60,
  height: 75,
} as const

/** Clearance between modules, and between a module and the frame. */
export const GAP = 2

export const BAY_COUNT = 4

/** 4 × 60 + 5 × 2 = 250 cm */
export const DERIVED_LENGTH = BAY_COUNT * MODULE.width + (BAY_COUNT + 1) * GAP

export type Bay = {
  index: number
  tone: string
  /** cm — centre of the bay along X, from the cart centre */
  x: number
}

const TONES = ['#3d8bff', '#e0672b', '#2fae6b', '#b06cf0'] as const

export const BAYS: readonly Bay[] = Array.from({ length: BAY_COUNT }, (_, index) => ({
  index,
  tone: TONES[index % TONES.length] ?? TONES[0],
  x: -DERIVED_LENGTH / 2 + GAP + MODULE.width / 2 + index * (MODULE.width + GAP),
}))

/** Centre of each clearance gap: the two ends plus the three joints. */
export const JOINTS: readonly number[] = Array.from(
  { length: BAY_COUNT + 1 },
  (_, i) => -DERIVED_LENGTH / 2 + GAP / 2 + i * (MODULE.width + GAP),
)
