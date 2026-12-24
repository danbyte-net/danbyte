import { parseSearchWith, stringifySearchWith } from "@tanstack/react-router"

/** One value of the address. The router reads each as JSON, so `?q=10.60` was
 * the number 10.6 and `?q=1e5` 100000. Here a number is one only when it is
 * written the way it reads back; anything else stays the text it is. */
function readValue(text: string): unknown {
  const value: unknown = JSON.parse(text)
  if (typeof value === "number" && String(value) !== text)
    throw new Error("Text that looks like a number")
  return value
}

export const parseSearch = parseSearchWith(readValue)
export const stringifySearch = stringifySearchWith(JSON.stringify, readValue)
