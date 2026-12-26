/** A blueprint handed to Add blueprint for review - from Save as blueprint
 * or an import that needs fixing. Held in this tab's sessionStorage and read
 * by /blueprints/new?draft=1; nothing is saved until Create. */
export interface BlueprintDraft {
  name: string
  description: string
  body: string
}

const KEY = "danbyte.blueprintDraft"

export function putDraft(d: BlueprintDraft): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(d))
  } catch {
    /* storage unavailable: the editor opens empty */
  }
}

export function readDraft(): BlueprintDraft | null {
  try {
    const raw = sessionStorage.getItem(KEY)
    if (!raw) return null
    const d = JSON.parse(raw) as Partial<BlueprintDraft>
    return {
      name: typeof d.name === "string" ? d.name : "",
      description: typeof d.description === "string" ? d.description : "",
      body: typeof d.body === "string" ? d.body : "",
    }
  } catch {
    return null
  }
}

export function clearDraft(): void {
  try {
    sessionStorage.removeItem(KEY)
  } catch {
    /* nothing to clear */
  }
}
