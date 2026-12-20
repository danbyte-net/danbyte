/**
 * One `[a-b]` range in a component name expands to that many components, so
 * "Disk[1-5]" creates Disk1 … Disk5 in a single submit. Any other text is
 * left alone, which keeps a literal name like "Disk[1-5]" impossible but
 * every ordinary name unaffected.
 *
 * Shared by the device-type template dialog and every device-page component
 * dialog, so multi-add means the same thing everywhere.
 */
export const NAME_RANGE_RE = /\[(\d+)-(\d+)\]/

/** Refuse to fan out beyond this in one submit - a typo like [1-99999]
 * shouldn't try to create 99k rows. */
export const RANGE_CAP = 128

/**
 * "Disk[1-5]" → ["Disk1", …, "Disk5"]; "Eth[01-04]" keeps the start bound's
 * zero padding (Eth01 … Eth04); "Eth[5-5]" is a range of one (["Eth5"]).
 * Returns `[name]` unchanged when there is no range, the bounds are reversed
 * or unparseable, or the span exceeds {@link RANGE_CAP}; the server refuses
 * such a name rather than storing its brackets. Mirrors `api/name_range.py`.
 */
export function expandNameRange(name: string): string[] {
  const m = name.match(NAME_RANGE_RE)
  if (!m || m.index === undefined) return [name]
  const lo = Number(m[1])
  const hi = Number(m[2])
  if (!Number.isFinite(lo) || !Number.isFinite(hi) || hi < lo) return [name]
  if (hi - lo + 1 > RANGE_CAP) return [name]
  const width = m[1].length > 1 && m[1].startsWith("0") ? m[1].length : 0
  const head = name.slice(0, m.index)
  const tail = name.slice(m.index + m[0].length)
  const out: string[] = []
  for (let i = lo; i <= hi; i++)
    out.push(head + String(i).padStart(width, "0") + tail)
  return out
}

/**
 * The name with its range covering `count` names from the same start:
 * "sw-[01-03]" for 12 is "sw-[01-12]". A name without a range gets one at its
 * end ("sw-" → "sw-[1-12]"), except for a single device.
 */
export function withNameCount(name: string, count: number): string {
  const n = Math.max(1, Math.trunc(count) || 1)
  const m = name.match(NAME_RANGE_RE)
  if (!m || m.index === undefined) return n === 1 ? name : `${name}[1-${n}]`
  const last = String(Number(m[1]) + n - 1).padStart(
    m[1].startsWith("0") ? m[1].length : 0,
    "0"
  )
  return (
    name.slice(0, m.index) +
    `[${m[1]}-${last}]` +
    name.slice(m.index + m[0].length)
  )
}

/** True when the name carries a range that {@link expandNameRange} will act
 * on - for showing a "creates N" hint before the user submits. */
export function hasNameRange(name: string): boolean {
  return expandNameRange(name).length > 1
}

/**
 * Run one create per expanded name, in order. Sequential on purpose: the
 * server enforces name uniqueness per device, so a clash partway through a
 * range reports the name that clashed instead of an unordered pile of
 * rejections. Whatever was created before the failure stays created.
 */
export async function createEach<T>(
  names: string[],
  post: (name: string) => Promise<T>
): Promise<{ last: T; count: number }> {
  let last!: T
  for (const name of names) last = await post(name)
  return { last, count: names.length }
}
