import type { QueryClient } from "@tanstack/react-query"

import type { IoProtocol } from "@/lib/api"

// I/O systems (#570): what the I/O systems tab, its dialogs and the device
// page share.

export const IO_PROTOCOLS: { value: IoProtocol; label: string }[] = [
  { value: "profinet", label: "PROFINET" },
  { value: "profibus", label: "PROFIBUS" },
  { value: "ethernet_ip", label: "EtherNet/IP" },
  { value: "modbus_tcp", label: "Modbus TCP" },
  { value: "other", label: "Other" },
]

/** The highest PROFIBUS address. */
export const PROFIBUS_MAX = 126

/** What a device's number and name are called on its bus. */
export function ioFieldLabels(protocol: IoProtocol) {
  return {
    number: protocol === "profibus" ? "PROFIBUS address" : "Device number",
    name: protocol === "profinet" ? "PROFINET name" : "Device name",
  }
}

/** The lowest free number from 1, as the server suggests it; null when a
 * PROFIBUS system has none left. */
export function nextIoNumber(
  protocol: IoProtocol,
  taken: Iterable<number | null>
): number | null {
  const used = new Set(taken)
  let n = 1
  while (used.has(n)) n++
  return protocol === "profibus" && n > PROFIBUS_MAX ? null : n
}

/** "3 on Line 2", or "Line 2" for a device without a number. */
export function ioDeviceText(m: {
  device_number: number | null
  io_system: { name: string }
}): string {
  return m.device_number != null
    ? `${m.device_number} on ${m.io_system.name}`
    : m.io_system.name
}

/** Every cached view an I/O system or one of its devices shows in. */
export function invalidateIoViews(qc: QueryClient) {
  for (const key of ["io-systems", "io-system", "io-devices"])
    void qc.invalidateQueries({ queryKey: [key] })
}
