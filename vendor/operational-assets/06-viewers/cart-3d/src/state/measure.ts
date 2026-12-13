import { create } from 'zustand'

/** A point in CENTIMETRES, cart space. */
export type Pt = readonly [number, number, number]

export type Measurement = {
  id: number
  a: Pt
  b: Pt
}

export const delta = (a: Pt, b: Pt): Pt => [b[0] - a[0], b[1] - a[1], b[2] - a[2]]

export const distance = (a: Pt, b: Pt) => {
  const d = delta(a, b)
  return Math.hypot(d[0], d[1], d[2])
}

type MeasureStore = {
  /** live cursor position on the model, null when the ray misses */
  hover: Pt | null
  /** true when the cursor locked onto a corner, edge midpoint or face centre */
  snapped: boolean
  /** first picked point, waiting for its pair */
  anchor: Pt | null
  measurements: Measurement[]
  setHover: (point: Pt | null, snapped: boolean) => void
  pick: (point: Pt) => void
  cancel: () => void
  undo: () => void
  clear: () => void
}

let nextId = 1

export const useMeasure = create<MeasureStore>((set) => ({
  hover: null,
  snapped: false,
  anchor: null,
  measurements: [],

  setHover: (hover, snapped) => set({ hover, snapped }),

  pick: (point) =>
    set((s) => {
      if (!s.anchor) return { anchor: point }
      return {
        anchor: null,
        measurements: [...s.measurements, { id: nextId++, a: s.anchor, b: point }],
      }
    }),

  cancel: () => set({ anchor: null }),
  undo: () => set((s) => ({ measurements: s.measurements.slice(0, -1), anchor: null })),
  clear: () => set({ measurements: [], anchor: null }),
}))
