/** A phone number as a `tel:` address: only what a dialler accepts. */
export function telHref(phone: string): string {
  return `tel:${phone.replace(/[^\d+#*]/g, "")}`
}
