// Host I/O for the Blood app. It holds no app logic: no cache policy, no eviction, no retries.
//
// Wire: the app's outbox is a run of records, little-endian, each padded to 4 bytes:
// [u32 id][u8 kind][u8 0][u16 0][u32 key_len][key][u64 offset][u64 length][u32 data_len][data].
// A reply is {id, status, data} with status 0 ok, 1 not found, 2 failed.

const READ = 1, CACHE_GET = 2, CACHE_PUT = 3, CACHE_DELETE = 4, CACHE_LIST = 5
const OK = 0, NOT_FOUND = 1, FAILED = 2
const EMPTY = new Uint8Array(0)

const dec = new TextDecoder('utf-8', { fatal: true })
const enc = new TextEncoder()

export function parseRequests(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength)
  const out = []
  let at = 0
  while (at < u8.byteLength) {
    const id = dv.getUint32(at, true), kind = dv.getUint8(at + 4), keyLen = dv.getUint32(at + 8, true)
    let p = at + 12
    const key = dec.decode(u8.subarray(p, p + keyLen))
    p += keyLen
    const offset = dv.getBigUint64(p, true), length = dv.getBigUint64(p + 8, true)
    const dataLen = dv.getUint32(p + 16, true)
    p += 20
    const data = u8.slice(p, p + dataLen)
    out.push({ id, kind, key, offset, length, data })
    at = (p + dataLen + 3) & ~3
  }
  return out
}

export function encodeRequestForTest({ id, kind, key, offset, length, data = EMPTY }) {
  const k = enc.encode(key)
  const b = new Uint8Array((12 + k.length + 20 + data.length + 3) & ~3)
  const dv = new DataView(b.buffer)
  dv.setUint32(0, id, true); dv.setUint8(4, kind); dv.setUint32(8, k.length, true)
  b.set(k, 12)
  const p = 12 + k.length
  dv.setBigUint64(p, offset, true); dv.setBigUint64(p + 8, length, true)
  dv.setUint32(p + 16, data.length, true)
  b.set(data, p + 20)
  return b
}

// blood_alloc may grow memory and detach every view, so fn builds its views from
// e.memory.buffer after the call.
function withAllocation(e, len, fn) {
  const size = Math.max(len, 1)
  const ptr = e.blood_alloc(size, 16) >>> 0
  if (!ptr) throw Error(`Wasm allocation failed (${size} bytes)`)
  try {
    return fn(ptr)
  } finally {
    e.blood_free(ptr, size)
  }
}

// Allocates, so never call it from the ui host's onFrame hook: growth there detaches
// the frame views the host is still reading.
export function takeRequests(e, handle) {
  const len = e.nx_requests_len(handle) >>> 0
  if (!len) return []
  return withAllocation(e, len, ptr => {
    const got = e.nx_take_requests(handle, ptr, len) >>> 0
    return parseRequests(new Uint8Array(e.memory.buffer, ptr, got))
  })
}

// Same onFrame restriction as takeRequests.
export async function deliverReplies(e, handle, replies) {
  for (const { id, status, data } of replies) {
    withAllocation(e, data.length, ptr => {
      new Uint8Array(e.memory.buffer, ptr, data.length).set(data)
      e.nx_reply(handle, id, status, ptr, data.length)
    })
  }
}

export class MemoryCache {
  #entries = new Map()
  async get(key) { return this.#entries.get(key)?.slice() ?? null }
  async put(key, bytes) { this.#entries.set(key, bytes.slice()) }
  async delete(key) { this.#entries.delete(key) }
  async list() { return [...this.#entries].map(([key, bytes]) => ({ key, size: bytes.length })) }
}

// The paths only name Cache API entries; nothing requests them from the server.
const CACHE_PREFIX = '/__nx_cache/'

export class CacheApiCache {
  constructor(name = 'nx') { this.name = name }
  #open() { return caches.open(this.name) }
  async get(key) {
    const res = await (await this.#open()).match(CACHE_PREFIX + key)
    return res ? new Uint8Array(await res.arrayBuffer()) : null
  }
  async put(key, bytes) { await (await this.#open()).put(CACHE_PREFIX + key, new Response(bytes)) }
  async delete(key) { await (await this.#open()).delete(CACHE_PREFIX + key) }
  async list() {
    const cache = await this.#open()
    return Promise.all((await cache.keys()).map(async req => ({
      key: new URL(req.url).pathname.slice(CACHE_PREFIX.length),
      // blob().size leaves the body on disk; arrayBuffer() would load the whole cache.
      size: (await (await cache.match(req)).blob()).size,
    })))
  }
}

function encodeList(entries) {
  const keys = entries.map(({ key }) => enc.encode(key))
  const out = new Uint8Array(keys.reduce((n, k) => n + 4 + k.length + 8, 0))
  const dv = new DataView(out.buffer)
  let at = 0
  keys.forEach((k, i) => {
    dv.setUint32(at, k.length, true)
    out.set(k, at + 4)
    dv.setBigUint64(at + 4 + k.length, BigInt(entries[i].size), true)
    at += 4 + k.length + 8
  })
  return out
}

export class Bridge {
  #storageTail = Promise.resolve()

  constructor({ fetchImpl = (...a) => fetch(...a), cache = new CacheApiCache() } = {}) {
    this.fetch = fetchImpl
    this.cache = cache
  }

  async run(requests) { return Promise.all(requests.map(r => this.one(r))) }

  async one(r) {
    try {
      const { status, data = EMPTY } = r.kind === READ ? await this.#read(r) : await this.#inOrder(() => this.#storage(r))
      return { id: r.id, status, data }
    } catch {
      return { id: r.id, status: FAILED, data: EMPTY }
    }
  }

  // Storage calls run one at a time in request order: the app expects a get, delete or
  // list to see the put it queued before it, and concurrent Cache API calls do not promise that.
  #inOrder(op) {
    const done = this.#storageTail.then(op)
    this.#storageTail = done.catch(() => {})
    return done
  }

  async #storage({ kind, key, data }) {
    switch (kind) {
      case CACHE_GET: {
        const hit = await this.cache.get(key)
        return hit ? { status: OK, data: hit } : { status: NOT_FOUND }
      }
      case CACHE_PUT:
        await this.cache.put(key, data)
        return { status: OK }
      case CACHE_DELETE:
        await this.cache.delete(key)
        return { status: OK }
      case CACHE_LIST:
        return { status: OK, data: encodeList(await this.cache.list()) }
      default:
        return { status: FAILED }
    }
  }

  async #read({ key, offset, length }) {
    const ranged = length > 0n
    const headers = ranged ? { Range: `bytes=${offset}-${offset + length - 1n}` } : {}
    const res = await this.fetch(key, { headers })
    if (res.status === 404) return { status: NOT_FOUND }
    if (res.status !== 200 && !(ranged && res.status === 206)) return { status: FAILED }
    const body = new Uint8Array(await res.arrayBuffer())
    if (!ranged) return { status: OK, data: body }
    if (res.status === 206) {
      return BigInt(body.length) === length ? { status: OK, data: body } : { status: FAILED }
    }
    // The server ignored Range and sent the whole file.
    if (BigInt(body.length) < offset + length) return { status: FAILED }
    return { status: OK, data: body.slice(Number(offset), Number(offset + length)) }
  }
}
