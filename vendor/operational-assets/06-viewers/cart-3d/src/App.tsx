import { Cart } from '@/components/Cart'
import { DropController } from '@/editor/DropController'
import { Elements } from '@/editor/Elements'
import { Gizmo } from '@/editor/Gizmo'
import { Inspector } from '@/editor/Inspector'
import { Keymap } from '@/editor/Keymap'
import { Outliner } from '@/editor/Outliner'
import { Palette } from '@/editor/Palette'
import { RoutePreview } from '@/editor/RoutePreview'
import { Toolbar } from '@/editor/Toolbar'
import { Workspace } from '@/editor/Workspace'
import { usePersistence } from '@/editor/usePersistence'
import { TapeReadout } from '@/editor/TapeReadout'
import { Measurements } from '@/measure/Measurements'
import { Stage } from '@/scene/Stage'
import { useDoc } from '@/state/doc'
import { useTools, type DropKind } from '@/state/tools'

export default function App() {
  usePersistence()
  const mode = useDoc((s) => s.mode)
  const requestDrop = useTools((s) => s.requestDrop)

  return (
    <div className="app">
      <Keymap />
      <Toolbar />

      <div className="body">
        <div
          className={mode === 'select' ? 'viewport' : 'viewport is-picking'}
          onDragOver={(e) => {
            e.preventDefault()
            e.dataTransfer.dropEffect = 'copy'
          }}
          onDrop={(e) => {
            e.preventDefault()
            const kind = e.dataTransfer.getData('application/x-cart-part') as DropKind
            if (kind !== 'box' && kind !== 'tube') return
            const rect = e.currentTarget.getBoundingClientRect()
            requestDrop(kind, [
              ((e.clientX - rect.left) / rect.width) * 2 - 1,
              -((e.clientY - rect.top) / rect.height) * 2 + 1,
            ])
          }}
        >
          <Stage>
            <Workspace>
              <Cart />
              <Elements />
            </Workspace>
            <Measurements />
            <RoutePreview />
            <Gizmo />
            <DropController />
          </Stage>
        </div>

        <aside className="sidebar">
          <Palette />
          <Outliner />
          <Inspector />
          <TapeReadout />
        </aside>
      </div>
    </div>
  )
}
