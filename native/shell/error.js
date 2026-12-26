(function bootstrapSoluneErrorPage(global) {
  'use strict'

  const STORAGE_KEY = 'solune.serverUrl'
  const retryButton = document.getElementById('retry-button')
  const setupButton = document.getElementById('setup-button')
  const status = document.getElementById('error-status')
  const savedPanel = document.getElementById('saved')
  const savedUrl = document.getElementById('saved-url')
  const nativeBridge =
    global.SoluneNative && typeof global.SoluneNative === 'object' ? global.SoluneNative : null

  function readSavedUrl() {
    try {
      const value = normalize(global.localStorage.getItem(STORAGE_KEY))
      if (value) return value
    } catch (_) {
      /* ignore */
    }
    if (nativeBridge && typeof nativeBridge.getLastUrl === 'function') {
      try {
        const value = normalize(nativeBridge.getLastUrl())
        if (value) return value
      } catch (_) {
        /* ignore */
      }
    }
    return ''
  }

  function normalize(raw) {
    const value = String(raw || '').trim()
    if (!value || /\s/.test(value) || /[\u0000-\u001f\u007f]/.test(value)) return ''
    try {
      const parsed = new URL(value)
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
      if (!parsed.hostname || parsed.username || parsed.password) return ''
      if (parsed.search || parsed.hash || value.includes('?') || value.includes('#')) return ''
      const basePath = parsed.pathname.replace(/\/+$/, '')
      return parsed.origin + basePath
    } catch (_) {
      return ''
    }
  }

  function setStatus(message, tone) {
    status.textContent = message || ''
    status.classList.toggle('error', tone === 'error')
    status.classList.toggle('success', tone === 'success')
  }

  const saved = readSavedUrl()
  if (saved && savedPanel && savedUrl) {
    savedUrl.textContent = saved
    savedPanel.hidden = false
  }

  if (retryButton) {
    retryButton.addEventListener('click', () => {
      const target = readSavedUrl()
      if (!target) {
        setStatus('没有可重试的服务器地址，请切换服务器重新配置。', 'error')
        return
      }
      setStatus(`正在重新连接 ${target} …`, 'success')
      if (nativeBridge && typeof nativeBridge.connect === 'function') {
        try {
          nativeBridge.connect(target)
          return
        } catch (_) {
          setStatus('无法启动原生客户端会话，请重试', 'error')
          return
        }
      }
      global.location.replace(`${target}/`)
    })
  }

  if (setupButton) {
    setupButton.addEventListener('click', () => {
      if (nativeBridge && typeof nativeBridge.openSetup === 'function') {
        try {
          nativeBridge.openSetup()
          return
        } catch (_) {
          /* fall through to local navigation */
        }
      }
      const next = new URL('index.html?setup=1', global.location.href)
      global.location.replace(next.href)
    })
  }
})(window)
