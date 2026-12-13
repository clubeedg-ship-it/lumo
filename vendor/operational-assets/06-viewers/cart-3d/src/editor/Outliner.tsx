import { useDoc } from '@/state/doc'

const GLYPH = { box: '▦', tube: '▬', run: '↝' } as const

/** Every authored element, newest last. Click to select, × to remove. */
export function Outliner() {
  const { elements, selected, select, remove } = useDoc()

  return (
    <section className="panel">
      <h2>
        Elements
        <em>{elements.length}</em>
      </h2>

      {elements.length === 0 ? (
        <p className="hint">Drag a part onto the model, or route a run.</p>
      ) : (
        <ul className="outliner">
          {elements.map((element) => (
            <li key={element.id} className={selected === element.id ? 'is-on' : undefined}>
              <button type="button" onClick={() => select(element.id)}>
                <span className="glyph" style={{ color: element.color }}>
                  {GLYPH[element.kind]}
                </span>
                {element.name}
              </button>
              <button type="button" className="kill" onClick={() => remove(element.id)}>
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
