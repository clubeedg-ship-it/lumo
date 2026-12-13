import { delta, distance, useMeasure } from '@/state/measure'
import { useDoc } from '@/state/doc'

const round = (v: number) => Math.round(v * 10) / 10

/** Numeric side of the tape tool — fixed size, never scales with the camera. */
export function TapeReadout() {
  const mode = useDoc((s) => s.mode)
  const { anchor, hover, measurements } = useMeasure()

  if (mode !== 'tape' && !measurements.length) return null

  const live = anchor && hover ? { a: anchor, b: hover } : null
  const last = measurements.at(-1)
  const shown = live ?? (last ? { a: last.a, b: last.b } : null)
  if (!shown) return null

  const d = delta(shown.a, shown.b)

  return (
    <section className="panel">
      <h2>
        Tape
        <em>{live ? 'live' : 'last'}</em>
      </h2>
      <dl className="readout">
        <div>
          <dt>Span</dt>
          <dd className="accent">{round(distance(shown.a, shown.b))} cm</dd>
        </div>
        <div>
          <dt>Length X</dt>
          <dd>{round(Math.abs(d[0]))} cm</dd>
        </div>
        <div>
          <dt>Depth Z</dt>
          <dd>{round(Math.abs(d[2]))} cm</dd>
        </div>
        <div>
          <dt>Height Y</dt>
          <dd>{round(Math.abs(d[1]))} cm</dd>
        </div>
      </dl>
      <p className="hint">U undo · C clear · Esc cancel</p>
    </section>
  )
}
