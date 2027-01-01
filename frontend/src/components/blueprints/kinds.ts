/** How a blueprint's object kinds read: many (headings) and one (rows).
 * The backend's KIND_LABELS in blueprints/schema.py says the same. */
export const KIND_TITLE: Record<string, string> = {
  rack: "Racks",
  device: "Devices",
  interface: "Interfaces",
  cable: "Cables",
  vlan: "VLANs",
  prefix: "Prefixes",
  ip: "IP addresses",
  floor_plan: "Floor plans",
  tile: "Racks on a floor plan",
  tray: "Cable trays",
}

export const KIND_ONE: Record<string, string> = {
  rack: "Rack",
  device: "Device",
  interface: "Interface",
  cable: "Cable",
  vlan: "VLAN",
  prefix: "Prefix",
  ip: "IP address",
  floor_plan: "Floor plan",
  tile: "Rack on a floor plan",
  tray: "Cable tray",
}
