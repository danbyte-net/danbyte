import { useSyncExternalStore } from "react"

/**
 * Cable ways in a 3D view (docs/dcim/racks.md → Cable ways → In 3D): one
 * `CableWayStore` per view holds the cable picked - in this layer, the
 * room's cable card or the Way card's Show in rack - and every rack's
 * layer lights that cable's way and ghosts the rest; the room's runs
 * ghost theirs too. `onPick`, given, takes a click instead of the store
 * (the room opens its cable card, which sets the store back).
 */
export class CableWayStore {
  private selectedId: string | null = null
  private portId: string | null = null
  private portsFirst = false
  private listeners = new Set<() => void>()
  private version = 0

  subscribe = (fn: () => void) => {
    this.listeners.add(fn)
    return () => {
      this.listeners.delete(fn)
    }
  }

  getVersion = () => this.version

  get selected(): string | null {
    return this.selectedId
  }

  /** The cable drawn lit from end to end, the others faded: the picked
   * one, else the selected port's - not while the ports come first. */
  get lit(): string | null {
    return this.selectedId ?? (this.portsFirst ? null : this.portId)
  }

  /** While the ports come first, the selected port's cable: as faded as
   * the rest but for a little, so its lamp reads and it can be followed. */
  get followed(): string | null {
    return this.selectedId || !this.portsFirst ? null : this.portId
  }

  private bump() {
    this.version++
    this.listeners.forEach((fn) => fn())
  }

  select(id: string | null) {
    if (this.selectedId === id) return
    this.selectedId = id
    this.bump()
  }

  /** The selected port's cable, and whether the ports come first. A port
   * selected after a cable was picked lets that one go. */
  setPort(id: string | null, portsFirst: boolean) {
    if (this.portId === id && this.portsFirst === portsFirst) return
    if (id && id !== this.portId) this.selectedId = null
    this.portId = id
    this.portsFirst = portsFirst
    this.bump()
  }

  toggle(id: string) {
    this.select(this.selectedId === id ? null : id)
  }
}

const noVersion = () => 0

/** Re-render on the store's changes. */
export function useCableWayStore(store: CableWayStore): string | null {
  useSyncExternalStore(store.subscribe, store.getVersion, noVersion)
  return store.selected
}
