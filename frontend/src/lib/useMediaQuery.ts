import { useSyncExternalStore } from 'react'

/** Whether a media query holds right now. False where there is no window to ask (tests, a server render). */
export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onChange) => {
      const list = window.matchMedia(query)
      list.addEventListener('change', onChange)
      return () => list.removeEventListener('change', onChange)
    },
    () => window.matchMedia(query).matches,
    () => false,
  )
}

/** A phone: the sidebar is a drawer. The CSS breakpoints for the same layout are `max-width: 720px`. */
export const PHONE = '(max-width: 720px)'
