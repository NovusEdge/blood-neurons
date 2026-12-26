// Glue between the vendored ui.web host and the app's nx_* exports.
import { start } from './vendor/ui-web/host.js'
import { Bridge, parseRequests } from './bridge.js'
import { MapCanvas } from './map_canvas.js'

const MAP_SLOT = 1
const bridge = new Bridge()
const map = new MapCanvas(document.getElementById('map'))
let app = null
let handle = null
let pendingFrame = null

// Runs fn over a fresh wasm allocation. blood_alloc may grow memory and detach every
// view, so fn must build its views from app.memory.buffer itself.
function withBuffer(len, fn) {
  const size = Math.max(len, 1)
  const ptr = app.blood_alloc(size, 16) >>> 0
  if (!ptr) throw Error(`Wasm allocation failed (${size} bytes)`)
  try {
    return fn(ptr)
  } finally {
    app.blood_free(ptr, size)
  }
}

function takeRequests() {
  const len = app.nx_requests_len(handle) >>> 0
  if (!len) return []
  return withBuffer(len, ptr => {
    const got = app.nx_take_requests(handle, ptr, len) >>> 0
    return parseRequests(new Uint8Array(app.memory.buffer, ptr, got).slice())
  })
}

function reply({ id, status, data }) {
  withBuffer(data.length, ptr => {
    new Uint8Array(app.memory.buffer, ptr, data.length).set(data)
    app.nx_reply(handle, id, status, ptr, data.length)
  })
}

function drawMap(surfaces) {
  const slot = surfaces.find(s => s.slotId === MAP_SLOT && s.visible)
  const [w, h] = map.place(slot ? slot.rect : [0, 0, 0, 0], devicePixelRatio)
  if (!slot || !app.nx_render(handle, w, h)) return
  const len = w * h * 4
  withBuffer(len, ptr => {
    app.nx_frame_copy(handle, ptr, len)
    map.blit(new Uint8Array(app.memory.buffer, ptr, len), w, h)
  })
}

function pump() {
  const frame = pendingFrame
  pendingFrame = null
  const requests = takeRequests()
  if (requests.length) bridge.run(requests).then(replies => replies.forEach(reply))
  drawMap(frame.surfaces)
}

function onFrame(frame) {
  // Test hook: the labels are canvas pixels, so the smoke test reads their text from here.
  window.nxFrame = { texts: frame.runs.map(r => r.text), surfaces: frame.surfaces }
  // Deferred: allocating here would detach the frame views the host is still reading.
  if (!pendingFrame) queueMicrotask(pump)
  pendingFrame = frame
}

start({ onOpen: (exports, opened) => { app = exports; handle = opened }, onFrame }).catch(err => {
  const box = document.getElementById('error')
  box.hidden = false
  box.textContent = err?.message ?? String(err)
})
