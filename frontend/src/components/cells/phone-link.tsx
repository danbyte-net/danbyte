import { telHref } from "@/lib/phone"

/** A phone number as a `tel:` link, so a click places the call through
 * whatever the desk uses (Teams, a softphone). Spaces and dashes stay in the
 * text; the link carries only what a dialler accepts. */
export function PhoneLink({ phone }: { phone: string }) {
  return (
    <a href={telHref(phone)} className="link font-mono">
      {phone}
    </a>
  )
}
