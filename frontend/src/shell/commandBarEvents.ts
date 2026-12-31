/** Opening the command bar from anywhere (a button, a shortcut) without knowing where it is drawn. */
const EVENT = 'clicker:command-bar'

export function openCommandBar() {
  window.dispatchEvent(new Event(EVENT))
}

export function onOpenCommandBar(listener: () => void) {
  window.addEventListener(EVENT, listener)
  return () => window.removeEventListener(EVENT, listener)
}

/** "Ctrl K" or "⌘K", as this computer says it. */
export const COMMAND_SHORTCUT =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'
