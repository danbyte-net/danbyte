// @vitest-environment jsdom
import type { ReactNode } from "react"
import {
  act,
  cleanup,
  configure,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { FileViewer } from "@/components/file-viewer"
import { ConfigText } from "@/components/oxidized/device-config-backups"
import type { ConfigMarkRule, ConfigMarks } from "@/lib/api"
import { setConfigMarksShown } from "@/lib/config-marks-pref"

import { MarkedConfig, summaryOf } from "./config-marks"
import { marksByLine } from "./use-config-marks"

const api = vi.hoisted(() => vi.fn())
const may = vi.hoisted(() => ({ view: true }))
const search = vi.hoisted(() => ({ line: undefined as number | undefined }))
const copied = vi.hoisted(() => vi.fn(async () => true))
vi.mock("@/lib/api", async (orig) => ({ ...(await orig<object>()), api }))
vi.mock("@/lib/clipboard", () => ({ copyWithToast: copied }))
vi.mock("@/lib/use-me", () => ({
  useMe: () => ({ me: { username: "x" }, canDo: () => may.view }),
}))
vi.mock("@tanstack/react-router", async (orig) => ({
  ...(await orig<object>()),
  useSearch: () => search,
  Link: ({ children, params }: { children: ReactNode; params: object }) => (
    <a href={`/rule/${Object.values(params)[0]}`}>{children}</a>
  ),
}))

const TEXT =
  "hostname sw1\ninterface Gi1\n switchport mode access\n!\nip http server\nsnmp-server community x RO\n"

const rule = (over: Partial<ConfigMarkRule>): ConfigMarkRule => ({
  id: "r1",
  name: "No web server",
  severity: "warning",
  extra: [],
  under: [],
  other: [],
  top: [],
  texts: [],
  more: false,
  ...over,
})
const RULES = [
  rule({ extra: [5] }),
  rule({
    id: "r2",
    name: "Access ports",
    severity: "critical",
    extra: [5],
    under: [[2, [0]]],
    top: [1],
    texts: [
      { in: [], line: "spanning-tree portfast" },
      { in: [], line: "ntp server 192.0.2.1" },
    ],
  }),
]
const answer = (over: Partial<ConfigMarks> = {}): ConfigMarks => ({
  text_id: "a",
  source: "oxidized",
  why: "",
  rules: RULES,
  unknown: 0,
  ...over,
})

function show(
  data: ConfigMarks,
  {
    text = TEXT,
    textId = "a",
    newest = true,
    source = "oxidized" as const,
    viewer = false,
    diff = "",
  } = {}
) {
  api.mockResolvedValue(data)
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MarkedConfig
        type="device"
        id="d"
        textId={textId}
        newest={newest}
        source={source}
      >
        {(marked) =>
          viewer ? (
            <FileViewer
              {...marked}
              text={text}
              filename="sw1.cfg"
              diff={diff}
              defaultView={diff ? "diff" : "file"}
            />
          ) : (
            <ConfigText {...marked} text={text} fileName="sw1.cfg" />
          )
        }
      </MarkedConfig>
    </QueryClientProvider>
  )
}
const marked = () =>
  [...document.querySelectorAll<HTMLElement>("[data-mark]")].map((e) => [
    Number(e.dataset.mark),
    e.textContent,
  ])

configure({ asyncUtilTimeout: 4000 })

beforeEach(() => {
  may.view = true
  search.line = undefined
  Element.prototype.scrollIntoView = vi.fn()
  setConfigMarksShown(true)
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList
  Range.prototype.getBoundingClientRect = () => new DOMRect()
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe("the lines", () => {
  it("lists every rule of a line, the worst first", () => {
    const by = marksByLine(RULES)
    expect([...by.keys()]).toEqual([2, 5])
    expect(by.get(5)!.map((m) => m.rule.id)).toEqual(["r2", "r1"])
    expect(by.get(2)![0].missing).toEqual([RULES[1].texts[0]])
  })

  it("has one entry for a rule on a line, and the heading too", () => {
    const r = rule({
      extra: [4],
      under: [[3, [0]]],
      other: [[4, [0]]],
      texts: [{ in: [], line: "transport input ssh" }],
    })
    const by = marksByLine([r])
    expect([...by.keys()]).toEqual([3, 4])
    expect(by.get(3)).toEqual([{ rule: r, missing: r.texts }])
    expect(by.get(4)).toEqual([{ rule: r, extra: true, must: r.texts }])
    expect(summaryOf([r], by)).toBe("2 lines break 1 rule")
  })

  it("counts lines and rules", () => {
    const say = (rules: ConfigMarkRule[]) =>
      summaryOf(rules, marksByLine(rules))
    expect(say(RULES)).toBe("2 lines break 2 rules")
    expect(say([rule({ extra: [1] })])).toBe("1 line breaks 1 rule")
    expect(say([rule({ top: [0], texts: [{ in: [], line: "x" }] })])).toBe(
      "1 rule fails"
    )
  })
})

describe.each([false, true])("marks (file viewer: %s)", (viewer) => {
  it("are drawn on the text that was checked", async () => {
    show(answer(), { viewer })
    await screen.findByText("2 lines break 2 rules")
    expect(marked()).toEqual([
      [2, "interface Gi1"],
      [5, "ip http server"],
    ])
    expect(screen.getByLabelText("Missing lines").textContent).toContain(
      "ntp server 192.0.2.1"
    )
    expect(api).toHaveBeenCalledTimes(1)
  })

  it("fit whatever ends the lines", async () => {
    show(answer(), { viewer, text: TEXT.replace(/\n/g, "\r\n") })
    await screen.findByText("2 lines break 2 rules")
    expect(marked()[1]).toEqual([5, "ip http server"])
  })

  it("are not drawn on another text", async () => {
    show(answer(), { viewer, textId: "b" })
    await screen.findByText("Not checked yet")
    expect(marked()).toEqual([])
    expect(screen.queryByText(/break/)).toBeNull()
  })

  it("are never copied", async () => {
    show(answer(), { viewer })
    await screen.findByText("2 lines break 2 rules")
    fireEvent.click(screen.getByRole("button", { name: "Copy" }))
    expect(copied).toHaveBeenCalledWith(TEXT, expect.anything())
  })

  it("go away with the switch, for the next page too", async () => {
    show(answer(), { viewer })
    fireEvent.click(await screen.findByRole("switch"))
    expect(marked()).toEqual([])
    expect(screen.queryByLabelText("Next line")).toBeNull()
    expect(localStorage.getItem("danbyte.configMarks.shown")).toBe("0")
    screen.getByText("2 lines break 2 rules")
  })

  it("are reached one by one, with what the rules say", async () => {
    show(answer(), { viewer })
    await screen.findByText("2 lines break 2 rules")
    fireEvent.click(screen.getByLabelText("Previous line"))
    await waitFor(() =>
      expect(document.activeElement?.getAttribute("data-mark")).toBe("5")
    )
    screen.getByText("2 of 2")
    const tip = document.querySelector("[data-slot=tooltip-content]")!
    expect(tip.textContent).toContain("Access ports")
    expect(tip.textContent).toContain("No web server")
    expect(tip.textContent).toContain("Not allowed")
    fireEvent.keyDown(document.activeElement!, { key: "Enter" })
    expect(document.activeElement!.getAttribute("href")).toBe("/rule/r2")
    fireEvent.click(screen.getByLabelText("Next line"))
    screen.getByText("1 of 2")
    await waitFor(() =>
      expect(
        document.querySelector("[data-slot=tooltip-content]")!.textContent
      ).toContain("spanning-tree portfast")
    )
  })
})

it("says what a line must be, and stops at the heading and at it", async () => {
  show(
    answer({
      rules: [
        rule({
          under: [[2, [0]]],
          other: [[3, [0]]],
          texts: [{ in: [], line: "switchport mode trunk" }],
        }),
      ],
    })
  )
  await screen.findByText("2 lines break 1 rule")
  const tip = () =>
    document.querySelector("[data-slot=tooltip-content]")?.textContent
  fireEvent.click(screen.getByLabelText("Next line"))
  await waitFor(() => expect(tip()).toContain("Missingswitchport mode trunk"))
  fireEvent.click(screen.getByLabelText("Next line"))
  await waitFor(() => expect(tip()).toContain("Must beswitchport mode trunk"))
  screen.getByText("2 of 2")
})

it("goes from the diff to the line in the file", async () => {
  show(answer(), {
    viewer: true,
    diff: "--- a\n+++ b\n@@ -5 +5 @@\n-no ip http server\n+ip http server\n",
  })
  await screen.findByText("2 lines break 2 rules")
  expect(marked()).toEqual([])
  fireEvent.click(screen.getByLabelText("Next line"))
  await waitFor(() =>
    expect(document.activeElement?.getAttribute("data-mark")).toBe("2")
  )
})

describe.each([false, true])("a link to a line (viewer: %s)", (viewer) => {
  const focused = () => document.activeElement?.getAttribute("data-mark")

  it("goes there once", async () => {
    search.line = 5
    show(answer(), { viewer })
    await waitFor(() => expect(focused()).toBe("5"))
    screen.getByText("2 of 2")
    fireEvent.click(screen.getByLabelText("Next line"))
    await waitFor(() => expect(focused()).toBe("2"))
  })

  it("marks that line also where the marks are off", async () => {
    setConfigMarksShown(false)
    search.line = 5
    show(answer(), { viewer })
    await waitFor(() => expect(focused()).toBe("5"))
    expect(marked()).toHaveLength(1)
  })

  it("goes nowhere in another text, or to a line without a mark", async () => {
    search.line = 5
    show(answer(), { viewer, textId: "b" })
    await screen.findByText("Not checked yet")
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    cleanup()
    search.line = 3
    show(answer(), { viewer })
    await screen.findByText("2 lines break 2 rules")
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
  })
})

describe("the backup's text", () => {
  it("is whole when it is too long for colours", async () => {
    const long = Array.from({ length: 50_000 }, (_, i) => `line ${i}`).join(
      "\n"
    )
    show(answer({ rules: [rule({ extra: [1, 700, 50_000] })] }), { text: long })
    await screen.findByText("3 lines break 1 rule")
    expect(marked()).toEqual([
      [1, "line 0"],
      [700, "line 699"],
      [50_000, "line 49999"],
    ])
    const pre = screen.getByTestId("config-text")
    // A marked line is a block of its own and needs no line end.
    expect(pre.textContent.length).toBe(long.length - 2)
  })

  it("shows a marked line that the search has left out", async () => {
    show(answer())
    await screen.findByText("2 lines break 2 rules")
    const find = screen.getByLabelText<HTMLInputElement>("Find in config")
    fireEvent.change(find, { target: { value: "http" } })
    expect(marked()).toHaveLength(1)
    fireEvent.click(screen.getByLabelText("Next line"))
    expect(find.value).toBe("")
    expect(marked()).toHaveLength(2)
  })
})

describe("the line above", () => {
  const settled = () => act(async () => void (await Promise.resolve()))

  it("isn't there when all passes or no rule asks", async () => {
    show(answer({ rules: [] }))
    await waitFor(() => expect(api).toHaveBeenCalled())
    await settled()
    expect(screen.queryByText("Configuration rules")).toBeNull()
    cleanup()
    show(answer({ rules: [], source: "", text_id: "" }))
    await settled()
    expect(screen.queryByText("Configuration rules")).toBeNull()
  })

  it("says nothing of an old version, or of another source", async () => {
    show(answer(), { textId: "b", newest: false })
    await settled()
    expect(screen.queryByText("Not checked yet")).toBeNull()
    cleanup()
    show(answer({ source: "stored" }), { textId: "b" })
    await settled()
    expect(screen.queryByText("Not checked yet")).toBeNull()
  })

  it("never takes not known for passed", async () => {
    show(answer({ rules: [], unknown: 2 }))
    await screen.findByText("2 not known")
  })

  it("asks nothing without the right to see rules", async () => {
    may.view = false
    show(answer())
    await settled()
    expect(api).not.toHaveBeenCalled()
  })
})
