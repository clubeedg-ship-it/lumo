import { DEFAULT_FRAME, type Element, type Frame } from '@/state/doc'

const KEY = 'cart-3d:doc:v1'

export type Saved = { elements: Element[]; frame: Frame }

export function save(doc: Saved) {
  try {
    localStorage.setItem(KEY, JSON.stringify(doc))
  } catch {
    /* quota or private mode — the in-memory doc is still fine */
  }
}

export function restore(): Saved | null {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<Saved>
    if (!Array.isArray(parsed.elements)) return null
    return { elements: parsed.elements, frame: { ...DEFAULT_FRAME, ...parsed.frame } }
  } catch {
    return null
  }
}

export function download(doc: Saved) {
  const blob = new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `cart-${new Date().toISOString().slice(0, 10)}.json`
  a.click()
  URL.revokeObjectURL(url)
}

export async function upload(file: File): Promise<Saved | null> {
  try {
    const parsed = JSON.parse(await file.text()) as Partial<Saved>
    if (!Array.isArray(parsed.elements)) return null
    return { elements: parsed.elements, frame: { ...DEFAULT_FRAME, ...parsed.frame } }
  } catch {
    return null
  }
}
