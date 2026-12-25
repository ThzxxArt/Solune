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

describe('admin clipboard fallback', () => {
  it('copies through the async API or the execCommand fallback', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    setClipboard({ writeText })
    await expect(copyText('user-id')).resolves.toBe(true)
    expect(writeText).toHaveBeenCalledWith('user-id')

    setClipboard(undefined)
    const exec = vi.fn(() => true)
    ;(document as any).execCommand = exec
    await expect(copyText('user-id')).resolves.toBe(true)
    expect(exec).toHaveBeenCalledWith('copy')
    expect(document.querySelector('textarea')).toBeNull()
    await expect(copyText('')).resolves.toBe(false)

    // A throwing execCommand must still remove the temporary textarea.
    ;(document as any).execCommand = vi.fn(() => {
      throw new Error('blocked')
    })
    await expect(copyText('user-id')).resolves.toBe(false)
    expect(document.querySelector('textarea')).toBeNull()
  })
})
