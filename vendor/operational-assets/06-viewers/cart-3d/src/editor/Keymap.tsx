import { useEffect } from 'react'
import { useDoc } from '@/state/doc'
import { useMeasure } from '@/state/measure'
import { useTools } from '@/state/tools'
import { commitRun } from '@/editor/commitRun'

const isTyping = (target: EventTarget | null) => {
  const el = target as HTMLElement | null
  return !!el && ['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)
}

/** Keyboard layer. No UI — just the bindings the toolbar advertises. */
export function Keymap() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target)) return

      const doc = useDoc.getState()
      const tools = useTools.getState()
      const measure = useMeasure.getState()
      const key = e.key.toLowerCase()
      const meta = e.metaKey || e.ctrlKey

      if (meta && key === 'z') {
        e.preventDefault()
        if (e.shiftKey) doc.redo()
        else doc.undo()
        return
      }
      if (meta && key === 'd') {
        e.preventDefault()
        if (doc.selected) doc.duplicate(doc.selected)
        return
      }

      switch (key) {
        case 'v':
          tools.clearDraft()
          doc.setMode('select')
          return
        case 'r':
          doc.setMode('route')
          return
        case 'm':
          tools.clearDraft()
          doc.setMode('tape')
          return
        case 'g':
          doc.setGizmo('translate')
          return
        case 'x':
          doc.setGizmo('rotate')
          return
        case 'c':
          if (doc.mode === 'tape') measure.clear()
          return
      }

      if (e.key === 'Enter') {
        e.preventDefault()
        commitRun()
        return
      }

      if (e.key === 'Escape') {
        if (doc.mode === 'route') tools.clearDraft()
        else if (doc.mode === 'tape') measure.cancel()
        else doc.select(null)
        return
      }

      if (e.key === 'Backspace' || e.key === 'Delete') {
        e.preventDefault()
        if (doc.mode === 'route') tools.popPoint()
        else if (doc.mode === 'tape') measure.undo()
        else if (doc.selected) doc.remove(doc.selected)
      }
    }

    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return null
}
