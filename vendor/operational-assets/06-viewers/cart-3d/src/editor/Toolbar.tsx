import { useRef } from 'react'
import { useDoc, type Mode } from '@/state/doc'
import { useTools } from '@/state/tools'
import { download, upload } from '@/editor/persistence'

const MODES: readonly { id: Mode; label: string; key: string }[] = [
  { id: 'select', label: 'Select', key: 'V' },
  { id: 'route', label: 'Route', key: 'R' },
  { id: 'tape', label: 'Tape', key: 'M' },
]

const SNAPS = [0.5, 1, 5, 10] as const

export function Toolbar() {
  const { mode, setMode, gizmo, setGizmo, snap, setSnap, undo, redo, past, future, elements, frame, load } =
    useDoc()
  const clearDraft = useTools((s) => s.clearDraft)
  const fileInput = useRef<HTMLInputElement>(null)

  const changeMode = (next: Mode) => {
    clearDraft()
    setMode(next)
  }

  return (
    <header className="toolbar">
      <div className="group">
        {MODES.map((m) => (
          <button
            key={m.id}
            type="button"
            className={mode === m.id ? 'chip is-on' : 'chip'}
            onClick={() => changeMode(m.id)}
          >
            {m.label}
            <kbd>{m.key}</kbd>
          </button>
        ))}
      </div>

      <div className="group">
        <button
          type="button"
          className={gizmo === 'translate' ? 'chip is-on' : 'chip'}
          onClick={() => setGizmo('translate')}
        >
          Move<kbd>G</kbd>
        </button>
        <button
          type="button"
          className={gizmo === 'rotate' ? 'chip is-on' : 'chip'}
          onClick={() => setGizmo('rotate')}
        >
          Rotate<kbd>X</kbd>
        </button>
      </div>

      <label className="group snap">
        <span>Snap</span>
        <select value={snap} onChange={(e) => setSnap(Number(e.target.value))}>
          {SNAPS.map((s) => (
            <option key={s} value={s}>
              {s} cm
            </option>
          ))}
        </select>
      </label>

      <div className="group">
        <button type="button" className="chip" disabled={!past.length} onClick={undo}>
          Undo
        </button>
        <button type="button" className="chip" disabled={!future.length} onClick={redo}>
          Redo
        </button>
      </div>

      <div className="group">
        <button type="button" className="chip" onClick={() => download({ elements, frame })}>
          Export
        </button>
        <button type="button" className="chip" onClick={() => fileInput.current?.click()}>
          Import
        </button>
        <input
          ref={fileInput}
          type="file"
          accept="application/json"
          hidden
          onChange={async (e) => {
            const file = e.target.files?.[0]
            if (!file) return
            const parsed = await upload(file)
            if (parsed) load(parsed)
            e.target.value = ''
          }}
        />
      </div>
    </header>
  )
}
