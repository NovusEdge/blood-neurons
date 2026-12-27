// Glue between the vendored ui.web host, the bridge and the app's nx_* exports.
import { start } from './vendor/ui-web/host.js'
import { Bridge, CacheApiCache, takeRequests, deliverReplies } from './bridge.js'
import { MapCanvas } from './map_canvas.js'

const MAP_SLOT = 1
const REGISTRY = 'packs/registry.json'
const query = new URLSearchParams(location.search)
const debug = query.get('debug') === '1'
const benchFrames = Number(query.get('bench') ?? 0)
const enc = new TextEncoder()
const bridge = new Bridge({ cache: new CacheApiCache('nx-v1') })
const map = new MapCanvas(document.getElementById('map'))

let app = null
let handle = null
let wakeUi = null
let wakeQueued = false
let pendingFrame = null
let inflight = 0
// The map's size in device pixels, and whether the bench owns the rendering.
let mapSize = [0, 0]
let benching = false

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
  mapSize = map.place(slot ? slot.rect : [0, 0, 0, 0], devicePixelRatio)
  if (benching || !slot || !app.nx_render(handle, ...mapSize, devicePixelRatio)) return
  blitFrame()
}

function blitFrame() {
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
    inflight++
    bridge.one(request)
      .then(reply => deliverReplies(app, handle, [reply]))
      .then(wake, err => showError(String(err)))
      .finally(() => inflight--)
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

const nextFrame = () => new Promise(requestAnimationFrame)

// Loading is over once nothing has been in flight for a second.
async function settled() {
  for (let quiet = 0; quiet < 60;) {
    await nextFrame()
    quiet = inflight === 0 && !app.nx_busy(handle) ? quiet + 1 : 0
  }
}

// `?bench=N`: N frames of the flythrough's camera path, each rendered whether or not it changed,
// as `nx-native --bench` does. `render` times nx_render, `frame` adds the copy to the canvas.
async function bench(frames) {
  const take = await (await fetch('flythrough.json', { cache: 'no-cache' })).json()
  await settled()
  benching = true
  const flights = { Home: 'home', FlyToLayer: 'mid', FlyToNeuron: 'near' }
  const times = []
  let cursor = 0, band = 'home'
  for (let i = 0; i < frames; i++) {
    const n = i % take.frames
    if (n === 0) [cursor, band] = [0, 'home']
    while (cursor < take.steps.length && take.steps[cursor].frame <= n) {
      const { cmd } = take.steps[cursor++]
      // The pack stays loaded and the window keeps its size.
      if (cmd.OpenPack || cmd.Resize) continue
      band = flights[Object.keys(cmd)[0]] ?? band
      withText(JSON.stringify(cmd), (p, len) => app.nx_command(handle, p, len))
    }
    wakeUi()
    await nextFrame()
    app.nx_redraw(handle)
    const start = performance.now()
    if (!app.nx_render(handle, ...mapSize, devicePixelRatio)) continue
    const rendered = performance.now()
    blitFrame()
    times.push({ band, render: rendered - start, frame: performance.now() - start })
  }
  benching = false
  report(times)
}

function report(times) {
  const quantiles = values => {
    values.sort((a, b) => a - b)
    const at = q => Number(values[Math.floor(q * (values.length - 1))].toFixed(2))
    return { p50: at(0.5), p95: at(0.95), frames: values.length }
  }
  const result = {}
  for (const band of ['all', 'home', 'mid', 'near']) {
    const rows = times.filter(t => band === 'all' || t.band === band)
    if (rows.length) result[band] = { render: quantiles(rows.map(t => t.render)), frame: quantiles(rows.map(t => t.frame)) }
  }
  const lines = Object.entries(result).map(([band, r]) =>
    `${band.padEnd(5)} render p50 ${r.render.p50} p95 ${r.render.p95} ms   frame p50 ${r.frame.p50} p95 ${r.frame.p95} ms   (${r.frame.frames})`)
  const text = [`bench: map ${map.c.width}x${map.c.height} px`, ...lines].join('\n')
  console.log(text)
  const box = document.body.appendChild(document.createElement('pre'))
  box.style.cssText = 'position:fixed;left:8px;top:56px;margin:0;padding:8px;background:#000c;color:#fff;z-index:10'
  box.textContent = text
  window.__nxBench = result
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
  openModels()
    .then(() => benchFrames > 0 && bench(benchFrames))
    .catch(err => showError(String(err)))
}

start({ onOpen, onFrame, onStart }).catch(err => showError(err?.message ?? String(err)))
