import { useDoc } from '@/state/doc'
import { useTools } from '@/state/tools'
import { createRun } from '@/editor/factory'

/** Turns the current draft into a run element. Shared by the button and Enter. */
export function commitRun() {
  const doc = useDoc.getState()
  const tools = useTools.getState()
  if (doc.mode !== 'route' || tools.draft.length < 2) return false
  doc.add(createRun([...tools.draft], tools.diameter, tools.bend, doc.elements.length + 1))
  tools.clearDraft()
  return true
}
