/**
 * The model is authored in centimetres — whole numbers, no float noise —
 * and converted to scene units (metres) at the last moment.
 */
export const cm = (value: number) => value / 100

export const cmTriple = (v: readonly [number, number, number]) =>
  [cm(v[0]), cm(v[1]), cm(v[2])] as [number, number, number]
