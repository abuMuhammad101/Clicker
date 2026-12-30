import { useCallback, useEffect, useState } from 'react'
import { apiGet, ApiError } from '@/lib/api'

/** Mirrors backend/schema/engine.py's build_registry(). */
export interface RegistryModel {
  model: string
  label: string
  label_singular: string
  route: string
  /** A lucide icon name from the model's Schema; absent means the generic icon. */
  icon?: string | null
  /** False: reached through the records that point at it, not listed in the sidebar. */
  nav?: boolean
  /** Whether this user may add one. */
  can_create?: boolean
  /** The heading of the menu section it sits in, if it is listed in one. */
  section?: string
}

export interface RegistryApp {
  app_label: string
  label: string
  models: RegistryModel[]
}

/** A heading in the sidebar and what sits under it, in the server's order (backend/foundation/menu.py). */
export interface MenuSection {
  key: string
  label: string
  models: RegistryModel[]
}

interface MenuSpec {
  key: string
  label: string
  models: { app_label: string; model: string }[]
}

/** The menu's references resolved to the registry's entries, each of which learns its section. */
export function readRegistry(apps: RegistryApp[], menu: MenuSpec[]) {
  const sections: MenuSection[] = menu.map(({ key, label, models }) => ({
    key,
    label,
    models: models.flatMap((ref) => {
      const found = findInRegistry(apps, ref.app_label, ref.model)
      if (!found) return []
      found.model.section = label
      return [found.model]
    }),
  }))
  return { apps, menu: sections }
}

type State =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; apps: RegistryApp[]; menu: MenuSection[] }

/** What modules and models exist. Fetched once per page load, by the shell. */
export function useRegistry() {
  const [state, setState] = useState<State>({ status: 'loading' })
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let cancelled = false
    apiGet<{ apps: RegistryApp[]; menu: MenuSpec[] }>('/registry/')
      .then(({ apps, menu }) => !cancelled && setState({ status: 'ready', ...readRegistry(apps, menu) }))
      .catch((error: unknown) => {
        if (cancelled) return
        const message = error instanceof ApiError ? error.message : 'Could not reach the API.'
        setState({ status: 'error', message })
      })
    return () => {
      cancelled = true
    }
  }, [attempt])

  const retry = useCallback(() => {
    setState({ status: 'loading' })
    setAttempt((n) => n + 1)
  }, [])

  return { state, retry }
}

/** The registry entries a path belongs to, if any. */
export function findInRegistry(apps: RegistryApp[], appLabel: string, model: string) {
  const app = apps.find((entry) => entry.app_label === appLabel)
  const found = app?.models.find((entry) => entry.model === model)
  return app && found ? { app, model: found } : null
}
