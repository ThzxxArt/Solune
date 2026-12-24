import { afterEach, describe, expect, it, vi } from 'vitest'
import { copyText } from '@/lib/clipboard'

const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard')

function setClipboard(value: any) {
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value })
}

function restoreClipboard() {
  if (originalClipboard) Object.defineProperty(navigator, 'clipboard', originalClipboard)
  else delete (navigator as any).clipboard
}

afterEach(() => {
  restoreClipboard()
  document.body.innerHTML = ''
  delete (document as any).execCommand
  vi.restoreAllMocks()
})

describe('clipboard fallback', () => {
  it('uses navigator.clipboard when available', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    setClipboard({ writeText })
    await expect(copyText('solune-link')).resolves.toBe(true)
    expect(writeText).toHaveBeenCalledWith('solune-link')
    await expect(copyText('')).resolves.toBe(false)
  })

  it('falls back to a temporary textarea when clipboard is unavailable or denied', async () => {
    setClipboard(undefined)
    const exec = vi.fn(() => true)
    ;(document as any).execCommand = exec
    await expect(copyText('invite-code')).resolves.toBe(true)
    expect(exec).toHaveBeenCalledWith('copy')
    expect(document.querySelector('textarea')).toBeNull()

    setClipboard({ writeText: vi.fn().mockRejectedValue(new Error('denied')) })
    exec.mockReturnValueOnce(false)
    await expect(copyText('secret')).resolves.toBe(false)
    expect(document.querySelector('textarea')).toBeNull()
  })

  it('returns false when the DOM fallback throws', async () => {
    setClipboard(undefined)
    ;(document as any).execCommand = vi.fn(() => {
      throw new Error('blocked')
    })
    await expect(copyText('text')).resolves.toBe(false)
  })
})
