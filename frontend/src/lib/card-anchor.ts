/** A settings card's anchor: the slug of its title, so a search result can link
 * straight to it without every call site declaring an id. */
export function cardAnchor(title: string): string {
  return title
    .toLowerCase()
    .replace(/&/g, " and ")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
}
