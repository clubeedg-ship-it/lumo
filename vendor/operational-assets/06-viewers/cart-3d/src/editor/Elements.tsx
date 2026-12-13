import { useDoc } from '@/state/doc'
import { ElementMesh } from '@/editor/ElementMesh'

export function Elements() {
  const elements = useDoc((s) => s.elements)
  return (
    <group>
      {elements.map((element) => (
        <ElementMesh key={element.id} element={element} />
      ))}
    </group>
  )
}
