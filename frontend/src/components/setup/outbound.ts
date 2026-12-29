/**
 * What Danbyte contacts on the internet by itself, as the Connectivity step
 * lists it (docs/features/onboarding.md#connectivity). `offline` is true only
 * where the airgap switch (DeploymentSettings.disable_update_check) really
 * stops the call; everything else names its own setting.
 */
export interface OutboundCall {
  label: string
  host: string
  /** Stopped by Offline. */
  offline: boolean
  /** When it happens, and what controls it otherwise. */
  info: string
}

export const OUTBOUND: OutboundCall[] = [
  {
    label: "Release checks and updates",
    host: "api.github.com",
    offline: true,
    info: "Four times a day, and when Settings → Updates opens. Automatic updates and upgrades download from the release repo too.",
  },
  {
    label: "Device library",
    host: "library.danbyte.net, danbyte-net.github.io, github.com",
    offline: true,
    info: "When someone browses or installs packs. Offline, packs are uploaded as a .zip.",
  },
  {
    label: "Map tiles",
    host: "openstreetmap.org",
    offline: false,
    info: "Each browser loads base map tiles while a map is open. Point the maps at your own tile server under Settings → Devices & maps → Site map.",
  },
  {
    label: "Document link check",
    host: "the linked sites",
    offline: false,
    info: "Once a day, every stored document link is checked. Imported device types bring vendor datasheet links.",
  },
  {
    label: "Address lookup",
    host: "nominatim.openstreetmap.org",
    offline: false,
    info: "Only when someone looks up a site's address or a region's boundary.",
  },
  {
    label: "Device type import from GitHub",
    host: "github.com",
    offline: false,
    info: "Only when someone imports device type YAML from a GitHub URL, with its elevation images.",
  },
  {
    label: "Vulnerability and end-of-life data",
    host: "nvd.nist.gov, osv.dev, endoflife.date",
    offline: false,
    info: "Off until turned on under Settings → Vulnerabilities and Compliance.",
  },
  {
    label: "Assistant model",
    host: "the configured provider",
    offline: false,
    info: "Off until an administrator picks a provider under Settings → Security.",
  },
]
