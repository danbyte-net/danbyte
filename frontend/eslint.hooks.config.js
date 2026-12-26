//  @ts-check

// One rule, on its own: a hook after an early return is a blank page, so this
// blocks in CI while the general lint is still advisory. `npm run lint:hooks`.

import { tanstackConfig } from "@tanstack/eslint-config"
import reactHooks from "eslint-plugin-react-hooks"

const parser = tanstackConfig.find((c) => c.languageOptions?.parser)
  ?.languageOptions?.parser

export default [
  {
    files: ["src/**/*.{ts,tsx,js,jsx}"],
    languageOptions: {
      parser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    // No exceptions by comment: there is no safe way to break this rule.
    linterOptions: { noInlineConfig: true },
    plugins: { "react-hooks": reactHooks },
    rules: { "react-hooks/rules-of-hooks": "error" },
  },
]
