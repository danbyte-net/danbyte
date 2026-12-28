import { InfoTip } from "@/components/ui/info-tip"

/** What the switch "Reconcile" of a DNS zone does. */
export function ReconcileTip() {
  return (
    <InfoTip>
      Reconcile compares the zone with your IP addresses at every sync. It links
      the records to them, fills in empty DNS names and lists names that differ.
      It never replaces a name, and changes nothing in DNS.
    </InfoTip>
  )
}
