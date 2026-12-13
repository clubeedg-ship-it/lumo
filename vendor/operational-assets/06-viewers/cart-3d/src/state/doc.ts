import { create } from 'zustand'
import { CART } from '@/config/cart'
import { BAY_COUNT, GAP, MODULE } from '@/config/modules'

/** Everything in CENTIMETRES. Rotations in degrees. */
export type Vec3 = [number, number, number]

export type Kind = 'box' | 'tube' | 'run'

type Common = {
  id: string
  name: string
  color: string
  /** centre point for box/tube; origin offset for a run */
  position: Vec3
  rotation: Vec3
}

export type BoxElement = Common & { kind: 'box'; size: Vec3 }
export type TubeElement = Common & { kind: 'tube'; diameter: number; length: number }
export type RunElement = Common & {
  kind: 'run'
  diameter: number
  bend: number
  points: Vec3[]
}

export type Element = BoxElement | TubeElement | RunElement

/** The locked parametric backdrop. Editable here, never draggable. */
export type Frame = {
  moduleWidth: number
  moduleDepth: number
  moduleHeight: number
  gap: number
  bayCount: number
  frameDepth: number
  clearance: number
  deckThickness: number
}

export const DEFAULT_FRAME: Frame = {
  moduleWidth: MODULE.width,
  moduleDepth: MODULE.depth,
  moduleHeight: MODULE.height,
  gap: GAP,
  bayCount: BAY_COUNT,
  frameDepth: CART.depth,
  clearance: CART.clearance,
  deckThickness: CART.deckThickness,
}

export type Mode = 'select' | 'tape' | 'route'

type Snapshot = { elements: Element[]; frame: Frame }

type DocStore = {
  elements: Element[]
  frame: Frame
  selected: string | null
  mode: Mode
  gizmo: 'translate' | 'rotate'
  snap: number
  past: Snapshot[]
  future: Snapshot[]

  setMode: (mode: Mode) => void
  setGizmo: (gizmo: 'translate' | 'rotate') => void
  setSnap: (snap: number) => void
  select: (id: string | null) => void

  add: (element: Element) => void
  update: (id: string, patch: Partial<Element>) => void
  remove: (id: string) => void
  duplicate: (id: string) => void
  setFrame: (patch: Partial<Frame>) => void

  undo: () => void
  redo: () => void
  load: (snapshot: Snapshot) => void
  reset: () => void
}

const snapshot = (s: DocStore): Snapshot => ({
  elements: structuredClone(s.elements),
  frame: { ...s.frame },
})

const HISTORY_LIMIT = 80

export const useDoc = create<DocStore>((set, get) => {
  /** Every mutation goes through here so undo is never forgotten. */
  const commit = (mutate: (s: DocStore) => Partial<DocStore>) =>
    set((s) => ({
      ...mutate(s),
      past: [...s.past, snapshot(s)].slice(-HISTORY_LIMIT),
      future: [],
    }))

  return {
    elements: [],
    frame: DEFAULT_FRAME,
    selected: null,
    mode: 'select',
    gizmo: 'translate',
    snap: 1,
    past: [],
    future: [],

    setMode: (mode) => set({ mode, selected: mode === 'select' ? get().selected : null }),
    setGizmo: (gizmo) => set({ gizmo }),
    setSnap: (snap) => set({ snap }),
    select: (selected) => set({ selected }),

    add: (element) => commit((s) => ({ elements: [...s.elements, element], selected: element.id })),

    update: (id, patch) =>
      commit((s) => ({
        elements: s.elements.map((e) => (e.id === id ? ({ ...e, ...patch } as Element) : e)),
      })),

    remove: (id) =>
      commit((s) => ({
        elements: s.elements.filter((e) => e.id !== id),
        selected: s.selected === id ? null : s.selected,
      })),

    duplicate: (id) =>
      commit((s) => {
        const source = s.elements.find((e) => e.id === id)
        if (!source) return {}
        const copy = structuredClone(source)
        copy.id = crypto.randomUUID()
        copy.name = `${source.name} copy`
        copy.position = [source.position[0] + 10, source.position[1], source.position[2]]
        return { elements: [...s.elements, copy], selected: copy.id }
      }),

    setFrame: (patch) => commit((s) => ({ frame: { ...s.frame, ...patch } })),

    undo: () =>
      set((s) => {
        const previous = s.past.at(-1)
        if (!previous) return {}
        return {
          ...previous,
          past: s.past.slice(0, -1),
          future: [snapshot(s), ...s.future].slice(0, HISTORY_LIMIT),
          selected: previous.elements.some((e) => e.id === s.selected) ? s.selected : null,
        }
      }),

    redo: () =>
      set((s) => {
        const next = s.future[0]
        if (!next) return {}
        return {
          ...next,
          past: [...s.past, snapshot(s)].slice(-HISTORY_LIMIT),
          future: s.future.slice(1),
          selected: next.elements.some((e) => e.id === s.selected) ? s.selected : null,
        }
      }),

    load: (loaded) => set({ ...loaded, past: [], future: [], selected: null }),
    reset: () => commit(() => ({ elements: [], frame: DEFAULT_FRAME, selected: null })),
  }
})

/** Bay centres derived live from the editable frame params. */
export const bayLayout = (frame: Frame) => {
  const length = frame.bayCount * frame.moduleWidth + (frame.bayCount + 1) * frame.gap
  const centres = Array.from(
    { length: frame.bayCount },
    (_, i) => -length / 2 + frame.gap + frame.moduleWidth / 2 + i * (frame.moduleWidth + frame.gap),
  )
  const joints = Array.from(
    { length: frame.bayCount + 1 },
    (_, i) => -length / 2 + frame.gap / 2 + i * (frame.moduleWidth + frame.gap),
  )
  const bodyHeight = frame.moduleHeight + frame.gap
  return {
    length,
    centres,
    joints,
    bodyHeight,
    bodyTop: frame.clearance + bodyHeight,
    deck: frame.clearance + bodyHeight + frame.deckThickness,
    sideMargin: (frame.frameDepth - frame.moduleDepth) / 2,
  }
}
