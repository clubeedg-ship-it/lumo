import { useDoc } from '@/state/doc'
import { useTools, type DropKind } from '@/state/tools'
import { commitRun } from '@/editor/commitRun'
import { runLength } from '@/editor/geometry'

const ITEMS: readonly { kind: DropKind; label: string; hint: string }[] = [
  { kind: 'box', label: 'Box', hint: '30 × 30 × 30' },
  { kind: 'tube', label: 'Tube', hint: 'Ø5 × 40' },
]

/** Drag a part onto the model. It lands on whatever surface it was dropped on. */
export function Palette() {
  const mode = useDoc((s) => s.mode)
  const setMode = useDoc((s) => s.setMode)
  const { diameter, bend, setPipe, draft, clearDraft } = useTools()

  return (
    <section className="panel palette">
      <h2>Parts</h2>
      <div className="palette-grid">
        {ITEMS.map((item) => (
          <div
            key={item.kind}
            className="part"
            draggable
            onDragStart={(e) => {
              e.dataTransfer.setData('application/x-cart-part', item.kind)
              e.dataTransfer.effectAllowed = 'copy'
            }}
          >
            <strong>{item.label}</strong>
            <em>{item.hint} cm</em>
          </div>
        ))}
      </div>

      <button
        type="button"
        className={mode === 'route' ? 'chip wide is-on' : 'chip wide'}
        onClick={() => setMode(mode === 'route' ? 'select' : 'route')}
      >
        Route a run<kbd>R</kbd>
      </button>

      {mode === 'route' && (
        <div className="stack">
          <NumberRow label="Ø" value={diameter} onCommit={(v) => setPipe({ diameter: v })} />
          <NumberRow label="Bend" value={bend} onCommit={(v) => setPipe({ bend: v })} />
          {draft.length > 0 ? (
            <>
              <p className="derived">
                {draft.length} {draft.length === 1 ? 'point' : 'points'} ·{' '}
                {Math.round(runLength(draft, bend) * 10) / 10} cm
              </p>
              <div className="row">
                <button
                  type="button"
                  className="chip"
                  disabled={draft.length < 2}
                  onClick={() => commitRun()}
                >
                  Finish<kbd>↵</kbd>
                </button>
                <button type="button" className="chip" onClick={clearDraft}>
                  Cancel
                </button>
              </div>
            </>
          ) : (
            <p className="hint">click points on the model · Backspace removes the last</p>
          )}
        </div>
      )}
    </section>
  )
}

function NumberRow({
  label,
  value,
  onCommit,
}: {
  label: string
  value: number
  onCommit: (v: number) => void
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <input
        type="number"
        min={0.5}
        step={0.5}
        value={value}
        onKeyDown={(e) => e.stopPropagation()}
        onChange={(e) => {
          const parsed = Number(e.target.value)
          if (Number.isFinite(parsed) && parsed > 0) onCommit(parsed)
        }}
      />
    </label>
  )
}
