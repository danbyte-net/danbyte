// @vitest-environment jsdom
import { fireEvent, render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import { CheckList } from "@/components/forms"
import { LockedFields } from "@/components/locked-fields"
import type { ObjectPermission, RBACGroup } from "@/lib/api"
import { groupOption, makesSuperusers } from "@/lib/superuser-guard"

const group = (id: number, strong: boolean) =>
  ({ id, name: `G${id}`, can_make_superusers: strong }) as RBACGroup

describe("the right to make superusers", () => {
  it("can't be picked with a group, but can be taken away", () => {
    expect(groupOption(group(1, true), false).disabled).toBe(true)
    expect(groupOption(group(1, true), false, [1]).disabled).toBeUndefined()
    expect(groupOption(group(1, true), true).disabled).toBeUndefined()
    expect(groupOption(group(2, false), false).disabled).toBeUndefined()
  })

  it("comes only with the verb on users", () => {
    const p = (object_types: string[], actions: string[]) =>
      ({ object_types, actions }) as ObjectPermission
    expect(makesSuperusers(p(["user"], ["grant_superuser"]))).toBe(true)
    expect(makesSuperusers(p(["*"], ["grant_superuser"]))).toBe(false)
    expect(makesSuperusers(p(["user"], ["change"]))).toBe(false)
    expect(makesSuperusers(undefined)).toBe(false)
  })

  it("shows why a row or a field can't be changed", () => {
    const onChange = vi.fn()
    render(
      <>
        <CheckList
          options={[groupOption(group(1, true), false)]}
          value={[]}
          onChange={onChange}
        />
        <LockedFields locked why="Ask a superuser.">
          <input aria-label="Server" />
        </LockedFields>
      </>
    )
    fireEvent.click(screen.getByRole("checkbox"))
    expect(onChange).not.toHaveBeenCalled()
    expect(screen.getByText("Can make superusers")).toBeTruthy()
    expect(screen.getByLabelText("Server").closest("fieldset")?.disabled).toBe(
      true
    )
    expect(screen.getByText("Ask a superuser.")).toBeTruthy()
  })
})
