// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import type { SiteAccessDirectory, SiteAccessResult } from "@/lib/api"
import { mountWithRouter } from "@/components/prtg/prtg-test-utils"

import { directoryRequest } from "./site-access"
import type { DirectoryDraft } from "./site-access"
import { SiteAccessPreviewList, directoryTaken } from "./site-access-fields"
import { SiteDirectoryGroups } from "./site-directory"

// Directory and SSO groups of the local IT groups: the site's Access tab and
// the setup's directory column.

const { apiMock } = vi.hoisted(() => ({
  apiMock: vi.fn<(path: string, init?: RequestInit) => Promise<unknown>>(),
}))
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: apiMock,
}))

const URL = "/api/rbac/site-access/directory/"
let listing: SiteAccessDirectory

beforeEach(() => {
  listing = {
    sources: [{ id: "tenant_ldap", kind: "ldap", name: "Acme directory" }],
    groups: [
      {
        id: 3,
        name: "North IT",
        kind: "site",
        site: { id: "n", name: "North" },
        mappings: [
          {
            id: "ldap:9",
            source: "tenant_ldap",
            source_name: "Acme directory",
            value: "CN=AD-Site-North-IT,DC=acme",
          },
        ],
      },
      {
        id: 4,
        name: "Head office",
        kind: "head_office",
        site: null,
        mappings: [],
      },
    ],
  }
  apiMock.mockReset()
  apiMock.mockImplementation(async (path, init) => {
    if (path.startsWith(URL) && !init?.method) return listing
    return undefined
  })
})
afterEach(cleanup)

describe("the Access tab", () => {
  const mount = () => mountWithRouter(() => <SiteDirectoryGroups siteId="n" />)

  it("lists each group's directory groups", async () => {
    mount()
    expect(await screen.findByText("CN=AD-Site-North-IT,DC=acme")).toBeTruthy()
    expect(screen.getByText("None")).toBeTruthy()
    expect(apiMock).toHaveBeenCalledWith(`${URL}?site=n`)
  })

  it("removes one", async () => {
    mount()
    fireEvent.click(
      await screen.findByRole("button", {
        name: "Remove CN=AD-Site-North-IT,DC=acme",
      })
    )
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(`${URL}ldap%3A9/`, {
        method: "DELETE",
      })
    )
  })

  it("adds one", async () => {
    mount()
    fireEvent.click(await screen.findByRole("button", { name: /Add mapping/ }))
    fireEvent.change(await screen.findByPlaceholderText("CN=…,OU=…,DC=…"), {
      target: { value: " CN=HQ,DC=acme " },
    })
    fireEvent.click(screen.getByRole("button", { name: "Add" }))
    await waitFor(() =>
      expect(apiMock).toHaveBeenCalledWith(URL, {
        method: "POST",
        body: JSON.stringify({
          source: "tenant_ldap",
          group_id: 3,
          value: "CN=HQ,DC=acme",
        }),
      })
    )
  })

  it("is hidden when no directory or SSO is set up", async () => {
    listing = { sources: [], groups: [] }
    const { container } = mount()
    await waitFor(() => expect(apiMock).toHaveBeenCalled())
    expect(container.textContent).toBe("")
    expect(screen.queryByText("Directory groups")).toBeNull()
  })

  it("keeps showing mappings without an Add when no source is offered", async () => {
    listing = { ...listing, sources: [] }
    mount()
    await screen.findByText("CN=AD-Site-North-IT,DC=acme")
    expect(screen.queryByRole("button", { name: /Add mapping/ })).toBeNull()
  })
})

describe("the setup's directory column", () => {
  const result = (
    directory: NonNullable<SiteAccessResult["groups"][number]["directory"]>
  ): SiteAccessResult => ({
    preview: true,
    groups: [
      {
        action: "create",
        kind: "site",
        site: { id: "n", name: "North" },
        group_id: null,
        name: "North IT",
        sees: "all",
        edits: true,
        notes: [],
        directory,
      },
    ],
    changes: [],
  })

  it("sends only typed groups, and nothing without a source", () => {
    const d: DirectoryDraft = {
      source: "ldap",
      groups: { n: " CN=N,DC=a ", head_office: "  " },
    }
    expect(directoryRequest(d)).toEqual({
      source: "ldap",
      groups: { n: "CN=N,DC=a" },
    })
    expect(directoryRequest({ ...d, source: null })).toBeUndefined()
    expect(directoryRequest({ source: "ldap", groups: {} })).toBeUndefined()
  })

  it("has a field per row once a source is picked, and shows a taken one", async () => {
    const onDirectory = vi.fn()
    const data = result({
      value: "CN=N",
      action: "taken",
      taken_by: "South IT",
    })
    mountWithRouter(() => (
      <SiteAccessPreviewList
        preview={{ data, error: null, ready: true }}
        directory={{ source: "ldap", groups: { n: "CN=N" } }}
        sources={[{ id: "ldap", kind: "ldap", name: "Directory" }]}
        onDirectory={onDirectory}
      />
    ))
    expect(await screen.findByText("Mapped to South IT")).toBeTruthy()
    expect(directoryTaken(data)).toBe(true)
    fireEvent.change(
      screen.getByRole("textbox", { name: "Directory group of North IT" }),
      { target: { value: "CN=X" } }
    )
    expect(onDirectory).toHaveBeenCalledWith({
      source: "ldap",
      groups: { n: "CN=X" },
    })
  })

  it("has no field without a source", async () => {
    mountWithRouter(() => (
      <SiteAccessPreviewList
        preview={{
          data: result({ value: "x", action: "create", taken_by: null }),
          error: null,
          ready: true,
        }}
        directory={{ source: null, groups: {} }}
        sources={[{ id: "ldap", kind: "ldap", name: "Directory" }]}
        onDirectory={() => {}}
      />
    ))
    await screen.findByText("North IT")
    expect(screen.queryByRole("textbox")).toBeNull()
  })
})
