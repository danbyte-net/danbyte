/** What the room flies to, and marks. A new `n` flies again. */
export interface SceneFocus {
  kind: "cable" | "tile" | "tray" | "area"
  id: string
  /** A tile's device inside its rack or cabinet. */
  deviceId?: string
  n: number
}
