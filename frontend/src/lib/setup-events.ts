// Opening the two first-run windows from anywhere. They are mounted once, in the
// app shell, and listen; who opens them does not have to load them.

export const GETTING_STARTED_EVENT = "danbyte:open-getting-started"
export const SETUP_EVENT = "danbyte:open-setup"

/** Opens the full getting-started list; a dismissed list is shown again. */
export function openGettingStarted() {
  window.dispatchEvent(new Event(GETTING_STARTED_EVENT))
}

/** Opens the setup wizard, also after it was finished. */
export function openSetupWizard() {
  window.dispatchEvent(new Event(SETUP_EVENT))
}
