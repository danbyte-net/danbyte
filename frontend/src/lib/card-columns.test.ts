import { describe, expect, it } from "vitest"

import { CARD_GAP, arrangeCards, columnsFor, placeCards } from "./card-columns"

const ends = (heights: number[], columns: number) => {
  const out = new Array<number>(columns).fill(0)
  placeCards(heights, columns).forEach((c, i) => {
    if (heights[i]) out[c] += heights[i] + CARD_GAP
  })
  return out
}
const gap = (h: number[], c: number) => {
  const e = ends(h, c)
  return Math.max(...e) - Math.min(...e)
}

describe("card columns", () => {
  it("reads across when that leaves no hole", () => {
    expect(placeCards([200, 200, 200, 200], 2)).toEqual([0, 1, 0, 1])
  })

  it("puts a tall card beside the short ones", () => {
    expect(gap([200, 250, 300, 800], 2)).toBeLessThan(80)
    expect(gap([700, 150, 200, 300, 120, 260], 2)).toBeLessThan(60)
    expect(gap([400, 380, 200, 210, 350, 150, 160], 3)).toBeLessThan(100)
  })

  it("gives a card that draws nothing no room", () => {
    expect(ends([300, 0, 300], 2)).toEqual([300 + CARD_GAP, 300 + CARD_GAP])
  })

  it("stays quick with many cards", () => {
    const many = Array.from({ length: 40 }, (_, i) => 100 + ((i * 53) % 300))
    const start = performance.now()
    expect(gap(many, 3)).toBeLessThan(400)
    expect(performance.now() - start).toBeLessThan(50)
  })

  it("keeps a card between a form's width and about 1000 px", () => {
    // The page beside the menu and the settings list, at 1440, 1920 and 2560.
    expect([600, 872, 1352, 1992].map((w) => columnsFor(w))).toEqual([
      1, 2, 2, 3,
    ])
    expect(columnsFor(1352, 1200)).toBe(3)
  })

  it("leaves the third column out when little would stand in it", () => {
    expect(arrangeCards([245, 256, 559], 3).count).toBe(2)
    expect(arrangeCards([300, 320, 310, 290, 280, 330], 3).count).toBe(3)
    expect(arrangeCards([400], 3).count).toBe(1)
    expect(arrangeCards([400, 0], 2).count).toBe(1)
  })
})
