import { useEffect, useRef } from 'react'
import { useDoc } from '@/state/doc'
import { restore, save } from '@/editor/persistence'

/** Restores the document on boot, then autosaves it after every quiet moment. */
export function usePersistence() {
  const load = useDoc((s) => s.load)
  const elements = useDoc((s) => s.elements)
  const frame = useDoc((s) => s.frame)
  const ready = useRef(false)

  useEffect(() => {
    const saved = restore()
    if (saved) load(saved)
    ready.current = true
  }, [load])

  useEffect(() => {
    if (!ready.current) return
    const timer = setTimeout(() => save({ elements, frame }), 400)
    return () => clearTimeout(timer)
  }, [elements, frame])
}
