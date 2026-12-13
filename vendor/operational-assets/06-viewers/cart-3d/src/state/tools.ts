import { create } from 'zustand'
import type { Vec3 } from '@/state/doc'

export type DropKind = 'box' | 'tube'

type ToolStore = {
  /** a palette item dropped on the canvas, waiting to be raycast into place */
  pendingDrop: { kind: DropKind; ndc: [number, number] } | null
  requestDrop: (kind: DropKind, ndc: [number, number]) => void
  clearDrop: () => void

  /** run being routed, point by point */
  draft: Vec3[]
  routeHover: Vec3 | null
  routeSnapped: boolean
  diameter: number
  bend: number
  addPoint: (point: Vec3) => void
  setRouteHover: (point: Vec3 | null, snapped: boolean) => void
  popPoint: () => void
  clearDraft: () => void
  setPipe: (patch: { diameter?: number; bend?: number }) => void
}

export const useTools = create<ToolStore>((set) => ({
  pendingDrop: null,
  requestDrop: (kind, ndc) => set({ pendingDrop: { kind, ndc } }),
  clearDrop: () => set({ pendingDrop: null }),

  draft: [],
  routeHover: null,
  routeSnapped: false,
  diameter: 4,
  bend: 6,
  addPoint: (point) => set((s) => ({ draft: [...s.draft, point] })),
  setRouteHover: (routeHover, routeSnapped) => set({ routeHover, routeSnapped }),
  popPoint: () => set((s) => ({ draft: s.draft.slice(0, -1) })),
  clearDraft: () => set({ draft: [], routeHover: null }),
  setPipe: (patch) => set(patch),
}))
