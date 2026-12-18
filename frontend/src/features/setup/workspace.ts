import { createContext, useContext } from 'react'
import { apiGet } from '@/lib/api'

/** One pack, as GET /api/workspace/ lists it. */
export interface PackOption {
  key: string
  label: string
  promise: string
  fits: string[]
  icon: string
  available: boolean
}

/** The company this database belongs to, and whether it still needs setting up. */
export interface Workspace {
  name: string
  pack: string | null
  pack_label: string | null
  /** The list the pack opens on, if this person may see it. */
  home: string | null
  fixed: boolean
  needs_setup: boolean
  can_set_up: boolean
  packs: PackOption[]
}

export function fetchWorkspace() {
  return apiGet<Workspace>('/workspace/')
}

/** The company as the setup gate loaded it; null on a server without setup. */
export const WorkspaceContext = createContext<Workspace | null>(null)

export function useWorkspace() {
  return useContext(WorkspaceContext)
}
