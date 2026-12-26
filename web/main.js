// Glue between the vendored ui.web host, the bridge and the app's nx_* exports.
import { start } from './vendor/ui-web/host.js'
import { Bridge, CacheApiCache, takeRequests, deliverReplies } from './bridge.js'
import { MapCanvas } from './map_canvas.js'

const MAP_SLOT = 1
const REGISTRY = 'packs/registry.json'
const query = new URLSearchParams(location.search)
const debug = query.get('debug') === '1'
const enc = new TextEncoder()
const bridge = new Bridge({ cache: new CacheApiCache('nx-v1') })
const map = new MapCanvas(document.getElementById('map'))

let app = null
let handle = null
let wakeUi = null
let wakeQueued = false
let pendingFrame = null

function showError(message) {
  const box = document.getElementById('error')
  box.hidden = false
  box.textContent = message
}

// blood_alloc may grow memory and detach every view, so fn must build its views from
// app.memory.buffer itself. Never call from onFrame: the host is still reading its own views.
function withAllocation(len, fn) {
  const size = Math.max(len, 1)
  const ptr = app.blood_alloc(size, 16) >>> 0
  if (!ptr) throw Error(`Wasm allocation failed (${size} bytes)`)
  try {
    return fn(ptr)
  } finally {
    app.blood_free(ptr, size)
  }
}

function withBytes(bytes, fn) {
  return withAllocation(bytes.length, ptr => {
    new Uint8Array(app.memory.buffer, ptr, bytes.length).set(bytes)
    return fn(ptr, bytes.length)
  })
}

const withText = (text, fn) => withBytes(enc.encode(text), fn)

// Several replies that land in one frame cost one ui step.
function wake() {
  if (wakeQueued || !wakeUi) return
  wakeQueued = true
  requestAnimationFrame(() => { wakeQueued = false; wakeUi() })
}

function drawMap(surfaces) {
  const slot = surfaces.find(s => s.slotId === MAP_SLOT && s.visible)
  const [w, h] = map.place(slot ? slot.rect : [0, 0, 0, 0], devicePixelRatio)
  if (!slot || !app.nx_render(handle, w, h, devicePixelRatio)) return
  const size = app.nx_frame_size(handle) >>> 0
  const fw = size >>> 16, fh = size & 0xffff
  const len = fw * fh * 4
  withAllocation(len, ptr => {
    app.nx_frame_copy(handle, ptr, len)
    map.blit(new Uint8Array(app.memory.buffer, ptr, len), fw, fh)
  })
}

function pump() {
  const { surfaces } = pendingFrame
  pendingFrame = null
  drawMap(surfaces)
  for (const request of takeRequests(app, handle)) {
    bridge.one(request).then(reply => deliverReplies(app, handle, [reply])).then(wake, err => showError(String(err)))
  }
  if (app.nx_busy(handle)) wake()
}

function onFrame(frame) {
  if (debug) {
    // Labels are canvas pixels, so the end-to-end test reads their text from here.
    window.__nxFrame = { texts: frame.runs.map(r => r.text), surfaces: frame.surfaces }
    window.__nxFrames = (window.__nxFrames ?? 0) + 1
  }
  // Deferred: allocating here would detach the frame views the host is still reading.
  if (!pendingFrame) queueMicrotask(pump)
  pendingFrame = frame
}

async function openModels() {
  const pack = query.get('pack')
  const url = new URL(REGISTRY, location.href).href
  const res = await fetch(url, { cache: 'no-cache' })
  if (res.ok) {
    const body = new Uint8Array(await res.arrayBuffer())
    const loaded = withText(url, (u, ulen) =>
      withBytes(body, (b, blen) => app.nx_registry(handle, u, ulen, b, blen, pack ? 0 : 1)))
    if (!loaded) showError(`${url} is not a model registry`)
  } else if (!pack) {
    showError(`${url}: HTTP ${res.status}`)
  }
  if (pack) withText(new URL(pack, location.href).href, (p, n) => app.nx_open(handle, p, n))
  wake()
}

function onOpen(exports, opened) {
  app = exports
  handle = opened
  if (query.get('hud') === '1') app.nx_hud(handle)
  if (debug) {
    window.__nxCommand = command => {
      const ok = !!withText(JSON.stringify(command), (p, n) => app.nx_command(handle, p, n))
      wake()
      return ok
    }
    window.__nxMemory = () => app.memory.buffer.byteLength
  }
}

function onStart(wakeHost) {
  wakeUi = wakeHost
  openModels().catch(err => showError(String(err)))
}

start({ onOpen, onFrame, onStart }).catch(err => showError(err?.message ?? String(err)))
