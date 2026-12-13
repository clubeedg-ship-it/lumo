import { useEffect, useState } from 'react'

type NumberFieldProps = {
  label: string
  value: number
  onCommit: (value: number) => void
  step?: number
  min?: number
}

/** Commits on blur or Enter, never per keystroke — one edit, one undo step. */
export function NumberField({ label, value, onCommit, step = 1, min }: NumberFieldProps) {
  const [draft, setDraft] = useState(String(value))
  useEffect(() => setDraft(String(value)), [value])

  const commit = () => {
    const parsed = Number(draft)
    if (Number.isFinite(parsed) && parsed !== value) onCommit(min !== undefined ? Math.max(min, parsed) : parsed)
    else setDraft(String(value))
  }

  return (
    <label className="field">
      <span>{label}</span>
      <input
        type="number"
        step={step}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur()
          if (e.key === 'Escape') setDraft(String(value))
          e.stopPropagation()
        }}
      />
    </label>
  )
}
