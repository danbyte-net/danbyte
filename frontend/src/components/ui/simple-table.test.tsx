// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { SimpleTable } from "./simple-table"

afterEach(cleanup)

const col = (id: string, flex = false) => ({
  id,
  header: id,
  flex,
  cell: () => `${id} cell`,
})

describe("SimpleTable widths", () => {
  it("shares the width between several elastic columns", () => {
    render(
      <SimpleTable
        data={[1]}
        getRowKey={(r) => r}
        columns={[col("from"), col("person", true), col("standby", true)]}
      />
    )
    expect(screen.getByText("person").style.width).toBe("50%")
    expect(screen.getByText("standby cell").style.width).toBe("50%")
    expect(screen.getByText("from").style.width).toBe("")
  })

  it("leaves a single elastic column alone", () => {
    render(
      <SimpleTable
        data={[1]}
        getRowKey={(r) => r}
        columns={[col("from"), col("person", true)]}
      />
    )
    expect(screen.getByText("person").style.width).toBe("")
  })
})
