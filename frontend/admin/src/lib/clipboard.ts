/** Copy text with a fallback for LAN HTTP browsers where navigator.clipboard is unavailable. */
export async function copyText(raw: string): Promise<boolean> {
  const text = String(raw ?? '')
  if (!text) return false
  if (typeof navigator !== 'undefined' && typeof navigator.clipboard?.writeText === 'function') {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      /* permission or insecure-context failure: fall through to execCommand */
    }
  }
  if (typeof document === 'undefined') return false
  try {
    const area = document.createElement('textarea')
    try {
      area.value = text
      area.setAttribute('readonly', '')
      area.style.position = 'fixed'
      area.style.top = '0'
      area.style.left = '-9999px'
      area.style.opacity = '0'
      document.body.appendChild(area)
      area.focus()
      area.select()
      if (typeof area.setSelectionRange === 'function') area.setSelectionRange(0, text.length)
      return typeof document.execCommand === 'function' && !!document.execCommand('copy')
    } finally {
      area.remove()
    }
  } catch {
    return false
  }
}

