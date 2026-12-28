// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { afterEach, expect, it, vi } from "vitest"

import { ChatAskForm } from "./chat-ask"

afterEach(cleanup)

const ask = {
  asked: "",
  steps: [
    {
      name: "delete",
      title: "Delete site Old office?",
      choices: [
        { label: "Delete", hint: "" },
        { label: "Keep", hint: "" },
      ],
    },
  ],
}
const answer = (label: string, press?: { id: string; label: string }) => {
  const onAnswer = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatAskForm
        ask={{ ...ask, press }}
        onAnswer={onAnswer}
        disabled={false}
      />
    </QueryClientProvider>
  )
  fireEvent.click(screen.getByRole("radio", { name: label }))
  fireEvent.submit(document.querySelector("form")!)
  return onAnswer.mock.calls[0] as unknown[]
}
const press = { id: "p1", label: "Delete" }

it("sends the id back for the answer that deletes, and only for that", () => {
  expect(answer("Delete", press)[1]).toBe("p1")
  cleanup()
  expect(answer("Keep", press)[1]).toBeUndefined()
  cleanup()
  expect(answer("Delete")[1]).toBeUndefined()
})

it("is one button when there is nothing to choose, and counts once", () => {
  const onAnswer = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatAskForm
        ask={{
          asked: 'There is no tag called "a" yet.',
          steps: [],
          press: { id: "p2", label: 'Create tag "a"' },
        }}
        onAnswer={onAnswer}
        disabled={false}
      />
    </QueryClientProvider>
  )
  const button = screen.getByRole("button", { name: 'Create tag "a"' })
  fireEvent.click(button)
  fireEvent.click(button)
  expect(onAnswer.mock.calls).toEqual([['Create tag "a"', "p2"]])
})
