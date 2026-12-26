/** A form's unsaved values, parked in this tab's sessionStorage while the
 * person steps out to another form - the device edit page's Add IP - and
 * read back once when they return. Nothing here is ever sent to the server. */

const PREFIX = "danbyte.formDraft:"

export function putFormDraft(key: string, value: unknown): void {
  try {
    sessionStorage.setItem(PREFIX + key, JSON.stringify(value))
  } catch {
    /* storage unavailable: the form reopens from the saved object */
  }
}

/** The parked draft, or null. Clear it once restored, so it restores once. */
export function readFormDraft<T>(key: string): T | null {
  try {
    const raw = sessionStorage.getItem(PREFIX + key)
    return raw == null ? null : (JSON.parse(raw) as T)
  } catch {
    return null
  }
}

export function clearFormDraft(key: string): void {
  try {
    sessionStorage.removeItem(PREFIX + key)
  } catch {
    /* nothing to clear */
  }
}
