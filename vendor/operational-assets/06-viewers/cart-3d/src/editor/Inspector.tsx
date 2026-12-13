import { bayLayout, useDoc, type Element, type Vec3 } from '@/state/doc'
import { NumberField } from '@/editor/NumberField'
import { runLength } from '@/editor/geometry'

const round = (v: number) => Math.round(v * 10) / 10

export function Inspector() {
  const { elements, selected, frame, update, remove, duplicate, setFrame } = useDoc()
  const element = elements.find((e) => e.id === selected) ?? null
  const layout = bayLayout(frame)

  return (
    <section className="panel inspector">
      {element ? (
        <>
          <h2>
            {element.name}
            <em>{element.kind}</em>
          </h2>
          <Shape element={element} update={update} />

          <h3>Position</h3>
          <Triple
            value={element.position}
            labels={['X', 'Y', 'Z']}
            onCommit={(position) => update(element.id, { position })}
          />

          <h3>Rotation</h3>
          <Triple
            value={element.rotation}
            labels={['X°', 'Y°', 'Z°']}
            step={15}
            onCommit={(rotation) => update(element.id, { rotation })}
          />

          <div className="row">
            <button type="button" className="chip" onClick={() => duplicate(element.id)}>
              Duplicate
            </button>
            <button type="button" className="chip danger" onClick={() => remove(element.id)}>
              Delete
            </button>
          </div>
        </>
      ) : (
        <>
          <h2>
            Frame
            <em>locked</em>
          </h2>
          <p className="derived">
            {layout.length} × {frame.frameDepth} cm · deck {layout.deck} cm
            <br />
            {frame.bayCount} × {frame.moduleWidth} + {frame.bayCount + 1} × {frame.gap} ={' '}
            {layout.length} cm · sides {layout.sideMargin} cm
          </p>

          <h3>Module</h3>
          <NumberField label="Width" value={frame.moduleWidth} onCommit={(v) => setFrame({ moduleWidth: v })} min={1} />
          <NumberField label="Depth" value={frame.moduleDepth} onCommit={(v) => setFrame({ moduleDepth: v })} min={1} />
          <NumberField label="Height" value={frame.moduleHeight} onCommit={(v) => setFrame({ moduleHeight: v })} min={1} />

          <h3>Frame</h3>
          <NumberField label="Bays" value={frame.bayCount} onCommit={(v) => setFrame({ bayCount: Math.round(v) })} min={1} />
          <NumberField label="Gap" value={frame.gap} onCommit={(v) => setFrame({ gap: v })} min={0} step={0.5} />
          <NumberField label="Depth" value={frame.frameDepth} onCommit={(v) => setFrame({ frameDepth: v })} min={1} />
          <NumberField label="Clearance" value={frame.clearance} onCommit={(v) => setFrame({ clearance: v })} min={0} />
          <NumberField label="Deck" value={frame.deckThickness} onCommit={(v) => setFrame({ deckThickness: v })} min={0.5} step={0.5} />
        </>
      )}
    </section>
  )
}

function Shape({
  element,
  update,
}: {
  element: Element
  update: (id: string, patch: Partial<Element>) => void
}) {
  if (element.kind === 'box') {
    return (
      <>
        <h3>Size</h3>
        <Triple
          value={element.size}
          labels={['L', 'H', 'D']}
          min={0.5}
          onCommit={(size) => update(element.id, { size })}
        />
      </>
    )
  }

  if (element.kind === 'tube') {
    return (
      <>
        <h3>Shape</h3>
        <NumberField label="Ø" value={element.diameter} step={0.5} min={0.5} onCommit={(v) => update(element.id, { diameter: v })} />
        <NumberField label="Length" value={element.length} min={0.5} onCommit={(v) => update(element.id, { length: v })} />
      </>
    )
  }

  return (
    <>
      <h3>Run</h3>
      <NumberField label="Ø" value={element.diameter} step={0.5} min={0.5} onCommit={(v) => update(element.id, { diameter: v })} />
      <NumberField label="Bend" value={element.bend} min={0} onCommit={(v) => update(element.id, { bend: v })} />
      <p className="derived">
        {element.points.length} points · centreline {round(runLength(element.points, element.bend))} cm
      </p>
    </>
  )
}

function Triple({
  value,
  labels,
  onCommit,
  step = 1,
  min,
}: {
  value: Vec3
  labels: [string, string, string]
  onCommit: (value: Vec3) => void
  step?: number
  min?: number
}) {
  return (
    <div className="triple">
      {labels.map((label, i) => (
        <NumberField
          key={label}
          label={label}
          value={value[i]!}
          step={step}
          min={min}
          onCommit={(v) => {
            const next = [...value] as Vec3
            next[i] = v
            onCommit(next)
          }}
        />
      ))}
    </div>
  )
}
