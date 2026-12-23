/** The fields of `next` that differ from what the server has. A save sends
 * these alone, so it never puts back what somebody else changed in the
 * meantime. A field the server doesn't read back (a password) always goes. */
export function changedOnly<T extends object>(
  next: T,
  saved: object | undefined
): Partial<T> {
  const was = saved as Record<string, unknown> | undefined
  return Object.fromEntries(
    Object.entries(next).filter(
      ([key, value]) =>
        value !== undefined &&
        JSON.stringify(value) !== JSON.stringify(was?.[key])
    )
  ) as Partial<T>
}
