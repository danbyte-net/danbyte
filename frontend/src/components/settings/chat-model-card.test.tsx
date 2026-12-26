// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"

import { ApiError } from "@/lib/api"
import { ChatModelCard } from "./chat-model-card"

Element.prototype.scrollIntoView = () => {}
afterEach(cleanup)

const api = vi.fn()
vi.mock("@/lib/api", async (orig) => ({
  ...(await orig<object>()),
  api: (...a: unknown[]) => api(...a),
}))

const provider = (kind: string, label: string) => ({
  kind,
  label,
  default_model: "",
  default_base_url: "",
  needs_key: kind !== "local",
  hint: "",
})

const connection = (over: object) => ({
  ai_provider: "azure",
  ai_model: "chat",
  ai_base_url: "https://acme.openai.azure.com",
  ai_verify_tls: true,
  ai_api_key_set: false,
  ai_auth: "entra",
  ai_directory_id: "dir",
  ai_client_id: "app",
  ai_authority: "",
  ai_client_secret_set: true,
  providers: [
    provider("openai", "OpenAI-compatible"),
    provider("azure", "Azure OpenAI"),
  ],
  ...over,
})

function show(over: object = {}) {
  api.mockResolvedValue(connection(over))
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatModelCard />
    </QueryClientProvider>
  )
}

const sent = () => {
  const put = api.mock.calls.find((c) => c[1]?.method === "PUT")
  return put && JSON.parse(put[1].body)
}

describe("ChatModelCard", () => {
  beforeEach(() => api.mockReset())

  it("asks for the application with Entra ID, and for no key", async () => {
    show()
    expect(await screen.findByLabelText("Deployment name")).toHaveProperty(
      "value",
      "chat"
    )
    expect(screen.getByLabelText("Directory (tenant) ID")).toBeTruthy()
    expect(screen.getByLabelText("Client secret")).toHaveProperty("value", "")
    expect(screen.queryByLabelText("API key")).toBeNull()
    expect(screen.queryByLabelText("Check the TLS certificate")).toBeNull()
  })

  it("asks for a key only, when that is the sign-in", async () => {
    show({ ai_auth: "key" })
    expect(
      await screen.findByLabelText("API key", { selector: "input" })
    ).toBeTruthy()
    expect(screen.queryByLabelText("Client secret")).toBeNull()
    expect(screen.queryByLabelText("Directory (tenant) ID")).toBeNull()
  })

  it("shows none of it for another provider", async () => {
    show({ ai_provider: "openai" })
    expect(await screen.findByLabelText("Model")).toBeTruthy()
    expect(screen.queryByLabelText("Deployment name")).toBeNull()
    expect(screen.queryByLabelText("Sign-in endpoint")).toBeNull()
  })

  it("sends what changed, and shows an error at its field", async () => {
    show()
    fireEvent.change(await screen.findByLabelText("Application (client) ID"), {
      target: { value: "other" },
    })
    api.mockRejectedValueOnce(
      new ApiError(400, { ai_client_secret: ["Enter it again: moved."] })
    )
    fireEvent.click(
      screen.getByRole("button", { name: "Save Assistant model" })
    )
    expect(await screen.findByText("Enter it again: moved.")).toBeTruthy()
    await waitFor(() => expect(sent()).toEqual({ ai_client_id: "other" }))
  })
})
