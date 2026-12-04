import { describe, expect, it } from "vitest"

import type { Document } from "@/lib/api"
import { isImageDoc } from "@/components/object-documents"

const doc = (over: Partial<Document>): Document =>
  ({
    url: "",
    file_name: "a.pdf",
    download_url: "/api/documents/1/download/",
    ...over,
  }) as Document

describe("image documents", () => {
  it("previews pictures", () => {
    for (const name of ["shot.png", "rack.JPG", "a.jpeg", "b.webp", "c.gif"])
      expect(isImageDoc(doc({ file_name: name }))).toBe(true)
  })

  it("leaves other files and links as downloads", () => {
    expect(isImageDoc(doc({ file_name: "contract.pdf" }))).toBe(false)
    expect(isImageDoc(doc({ file_name: "router.lcf" }))).toBe(false)
    expect(isImageDoc(doc({ file_name: "logo.svg" }))).toBe(false)
    expect(
      isImageDoc(
        doc({ url: "https://x/y.png", file_name: null, download_url: null })
      )
    ).toBe(false)
  })
})
