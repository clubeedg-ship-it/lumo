import { useDoc } from '@/state/doc'
import { useMeasure } from '@/state/measure'
import { Readout } from '@/measure/Readout'
import { Cursor } from '@/editor/Cursor'

/** Committed tapes stay visible in every mode; the live pick only in tape mode. */
export function Measurements() {
  const mode = useDoc((s) => s.mode)
  const { hover, snapped, anchor, measurements } = useMeasure()
  const active = mode === 'tape'

  return (
    <group>
      {measurements.map((m) => (
        <Readout key={m.id} a={m.a} b={m.b} />
      ))}
      {active && anchor && hover && <Readout a={anchor} b={hover} live />}
      {active && anchor && <Cursor at={[...anchor]} colour="#ffffff" />}
      {active && hover && (
        <Cursor at={[...hover]} colour={snapped ? '#ffd24a' : '#7f8792'} big={snapped} />
      )}
    </group>
  )
}
