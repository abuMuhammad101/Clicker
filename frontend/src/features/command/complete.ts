const SHOWN = 5

/**
 * Ways to finish a sentence, from the ones Command knows it can act on: those
 * that begin with what was typed, then those holding every word of it in any
 * order ("bills overdue" finds "How much is overdue?" only if both are there).
 */
export function completions(phrases: string[], typed: string): string[] {
  const text = typed.trimStart().toLowerCase()
  if (text.trim().length < 2) return []
  const words = text.split(/\s+/).filter(Boolean)
  const starts: string[] = []
  const holds: string[] = []
  for (const phrase of phrases) {
    const candidate = phrase.toLowerCase()
    if (candidate.trim() === text.trim()) continue
    if (candidate.startsWith(text)) starts.push(phrase)
    else if (words.every((word) => candidate.split(/[\s:]+/).some((part) => part.startsWith(word)))) holds.push(phrase)
  }
  return [...starts, ...holds].slice(0, SHOWN)
}
