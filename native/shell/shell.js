(function bootstrapSoluneShell(global) {
  'use strict'

  const STORAGE_KEY = 'solune.serverUrl'
  const PROBE_TIMEOUT_MS = 8000
  const VERSION = '0.1.25'

  const form = document.getElementById('connect-form')
  const input = document.getElementById('server-url')
  const connectButton = document.getElementById('connect-button')
  const retryButton = document.getElementById('retry-button')
  const clearButton = document.getElementById('clear-button')
  const status = document.getElementById('connect-status')
  const savedPanel = document.getElementById('saved-server')
  const savedText = document.getElementById('saved-server-url')
  const versionLabel = document.getElementById('shell-version')

  if (!form || !input || !connectButton || !status) return

  if (versionLabel) versionLabel.textContent = `Solune 客户端 · v${VERSION}`

  const params = new URLSearchParams(global.location.search)
  const nativeBridge =
    global.SoluneNative && typeof global.SoluneNative === 'object' ? global.SoluneNative : null
  const setupMode = params.has('setup')

  let busy = false
  let connectSeq = 0
  let activeProbe = null

  function isAndroid() {
    return /Android/i.test(global.navigator.userAgent || '')
  }

  function defaultServerUrl() {
    return isAndroid() ? 'http://10.0.2.2:8000' : 'http://127.0.0.1:8000'
  }

  function normalizeServerUrl(raw) {
    const value = String(raw == null ? '' : raw).trim()
    if (!value) {
      return { ok: false, code: 'empty', message: '请输入 Solune 服务器地址' }
    }
    let parsed
    try {
      parsed = new URL(value)
    } catch (_) {
      return { ok: false, code: 'invalid', message: '请输入以 http:// 或 https:// 开头的有效服务器地址' }
    }
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return { ok: false, code: 'scheme', message: '服务器地址只支持 http:// 或 https://' }
    }
    if (!parsed.hostname) {
      return { ok: false, code: 'host', message: '服务器地址缺少主机名' }
    }
    if (parsed.username || parsed.password) {
      return { ok: false, code: 'credentials', message: '服务器地址不能包含账号或密码' }
    }
    if (/\s/.test(value) || /[\u0000-\u001f\u007f]/.test(value)) {
      return { ok: false, code: 'invalid', message: '服务器地址不能包含空格或控制字符' }
    }
    if (parsed.search || parsed.hash || value.includes('?') || value.includes('#')) {
      return { ok: false, code: 'query', message: '服务器地址不能包含查询参数（?）或片段（#）' }
    }
    const basePath = parsed.pathname.replace(/\/+$/, '')
    const normalized = parsed.origin + basePath
    return { ok: true, url: normalized, origin: parsed.origin, basePath }
  }

  function readSavedUrl() {
    try {
      const value = global.localStorage.getItem(STORAGE_KEY)
      const normalized = normalizeServerUrl(value)
      if (normalized.ok) return normalized.url
    } catch (_) {
      /* storage may be unavailable; fall through to native prefs */
    }
    if (nativeBridge && typeof nativeBridge.getLastUrl === 'function') {
      try {
        const value = normalizeServerUrl(nativeBridge.getLastUrl())
        if (value.ok) return value.url
      } catch (_) {
        /* ignore native bridge errors */
      }
    }
    return ''
  }

  function healthUrl(serverUrl) {
    return `${serverUrl}/healthz`
  }

  function resolveProbedUrl(response, fallback) {
    try {
      const finalUrl = new URL(String((response && response.url) || ''))
      if (
        (finalUrl.protocol === 'http:' || finalUrl.protocol === 'https:') &&
        finalUrl.pathname.endsWith('/healthz')
      ) {
        const basePath = finalUrl.pathname.slice(0, -'/healthz'.length).replace(/\/+$/, '')
        return finalUrl.origin + basePath
      }
    } catch (_) {
      /* keep the requested URL when response.url is unavailable */
    }
    return fallback
  }

  function probeServer(serverUrl, options) {
    const timeoutMs = (options && options.timeoutMs) || PROBE_TIMEOUT_MS
    const fetchImpl = (options && options.fetchImpl) || global.fetch.bind(global)
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
    const externalSignal = options && options.signal
    let timedOut = false
    const onExternalAbort = () => {
      if (controller) controller.abort()
    }
    if (externalSignal) {
      if (externalSignal.aborted) onExternalAbort()
      else externalSignal.addEventListener('abort', onExternalAbort, { once: true })
    }
    let timer = null
    const timeoutResult = new Promise((resolve) => {
      timer = global.setTimeout(() => {
        timedOut = true
        if (controller) controller.abort()
        resolve({
          ok: false,
          code: 'timeout',
          message: '连接超时，请检查服务器地址、端口或网络',
        })
      }, timeoutMs)
    })
    return Promise.race([
      Promise.resolve()
        .then(() =>
          fetchImpl(`${healthUrl(serverUrl)}?probe=${Date.now()}`, {
            method: 'GET',
            credentials: 'omit',
            cache: 'no-store',
            signal: controller ? controller.signal : undefined,
          }),
        )
        .then(async (response) => {
          if (!response || !response.ok) {
            const code = response ? response.status : 0
            return {
              ok: false,
              code: 'http',
              message: code
                ? `服务器返回 HTTP ${code}，请确认地址与路径是否正确`
                : '服务器没有返回可用响应',
            }
          }
          let data = null
          try {
            data = await response.json()
          } catch (_) {
            data = null
          }
          if (!data || data.status !== 'ok') {
            return { ok: false, code: 'not_solune', message: '该地址不是可用的 Solune 服务' }
          }
          return {
            ok: true,
            version: typeof data.version === 'string' ? data.version : '',
            url: resolveProbedUrl(response, serverUrl),
          }
        })
        .catch((error) => {
          if (timedOut || (error && error.name === 'AbortError')) {
            return { ok: false, code: 'timeout', message: '连接超时，请检查服务器地址、端口或网络' }
          }
          if (global.navigator && global.navigator.onLine === false) {
            return { ok: false, code: 'offline', message: '当前设备处于离线状态，请连接网络后重试' }
          }
          return { ok: false, code: 'network', message: '无法连接到服务器，请检查地址、端口与网络' }
        }),
      timeoutResult,
    ]).finally(() => {
      global.clearTimeout(timer)
      if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort)
    })
  }

  function persistUrl(url) {
    try {
      global.localStorage.setItem(STORAGE_KEY, url)
    } catch (_) {
      /* storage may be unavailable (private mode); navigation still works */
    }
  }

  function clearSavedUrl() {
    try {
      global.localStorage.removeItem(STORAGE_KEY)
    } catch (_) {
      /* ignore */
    }
    if (nativeBridge && typeof nativeBridge.clearLastUrl === 'function') {
      try {
        nativeBridge.clearLastUrl()
      } catch (_) {
        /* ignore */
      }
    }
    try {
      const capacitor = global.Capacitor
      const plugin = capacitor && capacitor.Plugins && capacitor.Plugins.SoluneLink
      if (plugin && typeof plugin.clearServer === 'function') {
        const pending = plugin.clearServer({})
        if (pending && typeof pending.catch === 'function') pending.catch(() => {})
      }
    } catch (_) {
      /* ignore */
    }
  }

  /** iOS Capacitor keeps the trusted server base natively; remember it before leaving the shell. */
  function rememberServerForNative(serverUrl) {
    try {
      const capacitor = global.Capacitor
      const plugin = capacitor && capacitor.Plugins && capacitor.Plugins.SoluneLink
      if (!plugin || typeof plugin.setServer !== 'function') return null
      const pending = plugin.setServer({ url: serverUrl })
      return pending && typeof pending.then === 'function' ? pending : null
    } catch (_) {
      return null
    }
  }

  function renderSaved(url) {
    if (!savedPanel || !savedText || !clearButton) return
    if (url) {
      savedText.textContent = url
      savedPanel.hidden = false
    } else {
      savedText.textContent = ''
      savedPanel.hidden = true
    }
  }

  function setStatus(message, tone) {
    status.textContent = message || ''
    status.classList.toggle('error', tone === 'error')
    status.classList.toggle('success', tone === 'success')
  }

  function setBusy(next) {
    busy = next
    connectButton.disabled = next
    retryButton.disabled = next
    input.setAttribute('aria-busy', next ? 'true' : 'false')
  }

  function failValidation(result) {
    input.setAttribute('aria-invalid', 'true')
    setStatus(result.message, 'error')
    input.focus()
  }

  function enterServer(serverUrl, version, persist) {
    if (persist) persistUrl(serverUrl)
    renderSaved(readSavedUrl())
    const label = version ? `Solune ${version}` : 'Solune'
    setStatus(`已连接 ${label}，正在进入…`, 'success')
    if (nativeBridge && typeof nativeBridge.connect === 'function') {
      try {
        nativeBridge.connect(serverUrl)
        return
      } catch (_) {
        setStatus('无法启动原生客户端会话，请重试', 'error')
        setBusy(false)
        return
      }
    }
    const enter = () => global.location.replace(`${serverUrl}/`)
    const remembered = rememberServerForNative(serverUrl)
    if (remembered) {
      remembered.then(enter, enter)
      return
    }
    enter()
  }

  async function connect(raw, options) {
    if (busy) return { ok: false, code: 'busy' }
    const opts = options || {}
    const normalized = normalizeServerUrl(raw)
    if (!normalized.ok) {
      failValidation(normalized)
      return normalized
    }
    input.removeAttribute('aria-invalid')
    input.value = normalized.url
    const seq = ++connectSeq
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null
    activeProbe = controller
    setBusy(true)
    setStatus(opts.auto ? '正在连接已保存的服务器…' : `正在连接 ${normalized.url} …`)
    if (retryButton) retryButton.hidden = true

    const probe = await probeServer(normalized.url, controller ? { signal: controller.signal } : undefined)
    if (seq !== connectSeq) return { ok: false, code: 'cancelled' }
    activeProbe = null
    if (!probe.ok) {
      setBusy(false)
      setStatus(probe.message, 'error')
      if (retryButton) retryButton.hidden = false
      if (opts.auto) {
        // Keep focus on the button when a saved server is unreachable so the user can retry quickly.
        retryButton.focus()
      }
      return probe
    }
    const target = probe.url || normalized.url
    input.value = target
    enterServer(target, probe.version, opts.persist !== false)
    return { ok: true, url: target, version: probe.version }
  }

  function updateSavedPanel() {
    renderSaved(readSavedUrl())
  }

  const queryUrl = params.get('url') || params.get('server') || ''
  const lastSaved = readSavedUrl()
  input.value = queryUrl || lastSaved || defaultServerUrl()
  updateSavedPanel()

  form.addEventListener('submit', (event) => {
    event.preventDefault()
    void connect(input.value)
  })

  if (retryButton) {
    retryButton.addEventListener('click', () => {
      void connect(input.value)
    })
  }

  if (clearButton) {
    clearButton.addEventListener('click', () => {
      connectSeq += 1
      if (activeProbe) {
        activeProbe.abort()
        activeProbe = null
      }
      setBusy(false)
      clearSavedUrl()
      input.value = defaultServerUrl()
      input.removeAttribute('aria-invalid')
      if (retryButton) retryButton.hidden = true
      setStatus('已清除保存的服务器地址', 'success')
      updateSavedPanel()
      input.focus()
    })
  }

  if (!setupMode) {
    const initial = queryUrl || lastSaved
    if (initial) {
      void connect(initial, { auto: !queryUrl, persist: true })
    }
  } else if (lastSaved) {
    setStatus('正在重新配置服务器：修改地址后点击“连接并进入”。')
  }

  // Expose a tiny read-only surface for automated tests and diagnostics.
  global.__soluneShell = {
    normalizeServerUrl,
    probeServer,
    healthUrl,
    defaultServerUrl,
    storageKey: STORAGE_KEY,
    version: VERSION,
  }
})(window)
