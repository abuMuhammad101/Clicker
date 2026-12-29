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
  /** What one piece of work can be called (the first is the pack's own word). */
  nouns: string[]
  /** Parts a company can switch off, with the question that decides each. */
  optional: { model: string; question: string }[]
  /** The home record's steps, to rename. */
  steps: { value: string; label: string }[]
  /** The plural of each noun, in the same order. */
  plurals?: string[]
  /** The pack's own lists, home first: what the setup preview draws as the sidebar. */
  parts?: { model: string; label: string; icon: string | null; home: boolean; neutral_label?: string | null }[]
  /** The sidebar group those lists sit in. */
  group?: string | null
  /** The roles the pack creates, and the one the person setting up receives. */
  roles?: string[]
  top_role?: string | null
  /** Names the roles take when the company switches `when_off` off. */
  neutral_roles?: { when_off: string; names: Record<string, string> } | null
  /** The steps' starting names when the company switches `neutral_when_off` off. */
  neutral_states?: Record<string, string> | null
  /** The neutral words also apply unless one piece of work is called this. */
  neutral_unless_noun?: string | null
  /** What the home list is called before the company picks a word. */
  home_label?: string
  /** Can run beside another pack, and the lists it brings when it does. */
  addable?: boolean
  added?: { model: string; label: string; icon: string | null; home: boolean; neutral_label?: string | null }[]
  neutral_when_off?: string | null
}

/** The company this database belongs to, and whether it still needs setting up. */
export interface Workspace {
  name: string
  pack: string | null
  pack_label: string | null
  /** Packs run beside the first one. */
  also?: string[]
  /** The list the pack opens on, if this person may see it. */
  home: string | null
  fixed: boolean
  needs_setup: boolean
  can_set_up: boolean
  words: Record<string, unknown>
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
