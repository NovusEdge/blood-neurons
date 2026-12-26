import { test, expect } from 'bun:test'
import { Bridge, parseRequests, encodeRequestForTest, takeRequests, deliverReplies, MemoryCache } from './bridge.js'

const read = (id, offset, length) => ({ id, kind: 1, key: 'seg/0000.bin', offset, length, data: new Uint8Array(0) })
const storage = (id, kind, key, data = new Uint8Array(0)) => ({ id, kind, key, offset: 0n, length: 0n, data })
const serving = response => new Bridge({ fetchImpl: async () => response, cache: new MemoryCache() })

// Byte-for-byte what the Blood encoder must emit, so both sides have one reference.
test('parses the documented record layout', () => {
  const u8 = new Uint8Array([
    7, 0, 0, 0, 3, 0, 0, 0, 2, 0, 0, 0, 0x61, 0x62,
    1, 0, 0, 0, 0, 0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0,
    3, 0, 0, 0, 9, 8, 7, 0, 0, 0,
  ])
  const two = new Uint8Array(u8.length * 2)
  two.set(u8)
  two.set(u8, u8.length)
  const want = { id: 7, kind: 3, key: 'ab', offset: 1n, length: 2n, data: new Uint8Array([9, 8, 7]) }
  expect(u8.length % 4).toBe(0)
  expect(parseRequests(two)).toEqual([want, want])
})

test('round trip of the request record with data', () => {
  const r = { id: 3, kind: 3, key: 'k', offset: 0n, length: 0n, data: new Uint8Array([9, 8]) }
  expect(parseRequests(encodeRequestForTest(r))).toEqual([r])
})

test('range fetch sends a Range header and returns the bytes', async () => {
  const seen = []
  const fetchImpl = async (url, init) => { seen.push([url, init.headers.Range]); return new Response(new Uint8Array(100).fill(9), { status: 206 }) }
  const [r] = await new Bridge({ fetchImpl, cache: new MemoryCache() }).run([read(1, 100n, 100n)])
  expect(seen).toEqual([['seg/0000.bin', 'bytes=100-199']])
  expect(r.status).toBe(0)
  expect(r.data.length).toBe(100)
})

test('200 with the whole file is sliced to the range', async () => {
  const whole = Uint8Array.from({ length: 300 }, (_, i) => i % 256)
  const [r] = await serving(new Response(whole, { status: 200 })).run([read(1, 100n, 100n)])
  expect(r.status).toBe(0)
  expect(Array.from(r.data.slice(0, 3))).toEqual([100, 101, 102])
  expect(r.data.length).toBe(100)
})

test('206 of the wrong length fails', async () => {
  const [r] = await serving(new Response(new Uint8Array(99), { status: 206 })).run([read(1, 100n, 100n)])
  expect(r.status).toBe(2)
})

test('200 that is neither the range nor the whole file fails', async () => {
  const [r] = await serving(new Response('<html>oops</html>', { status: 200 })).run([read(1, 100n, 100n)])
  expect(r.status).toBe(2)
})

test('missing and refused reads are told apart', async () => {
  const [missing] = await serving(new Response('nope', { status: 404 })).run([read(1, 0n, 4n)])
  const [refused] = await serving(new Response('nope', { status: 500 })).run([read(2, 0n, 0n)])
  expect([missing.status, refused.status]).toEqual([1, 2])
})

test('a whole-resource read refuses a partial answer', async () => {
  const [r] = await serving(new Response(new Uint8Array(4), { status: 206 })).run([read(1, 0n, 0n)])
  expect(r.status).toBe(2)
})

test('cache put, get, list, delete', async () => {
  const cache = new MemoryCache()
  const b = new Bridge({ fetchImpl: async () => { throw Error('no network') }, cache })
  const key = 'ab'.repeat(32)
  const put = storage(1, 3, key, new Uint8Array([1, 2, 3]))
  const get = storage(2, 2, key)
  const [p, g, l, d] = await b.run([put, get, storage(3, 5, ''), storage(4, 4, key)])
  expect([p.status, g.status, l.status, d.status]).toEqual([0, 0, 0, 0])
  expect(Array.from(g.data)).toEqual([1, 2, 3])
  expect(l.data.length).toBe(4 + 64 + 8)
  const dv = new DataView(l.data.buffer)
  expect([dv.getUint32(0, true), new TextDecoder().decode(l.data.subarray(4, 68)), dv.getBigUint64(68, true)])
    .toEqual([64, key, 3n])
  const [miss] = await b.run([get])
  expect(miss.status).toBe(1)
})

test('a get sees the put queued before it, even when the put is slow', async () => {
  class SlowPut extends MemoryCache {
    async put(key, bytes) {
      await new Promise(done => setTimeout(done, 5))
      await super.put(key, bytes)
    }
  }
  const b = new Bridge({ cache: new SlowPut() })
  const [, g] = await b.run([storage(1, 3, 'k', new Uint8Array([4])), storage(2, 2, 'k')])
  expect(g.status).toBe(0)
})

test('a failing put does not block later storage calls', async () => {
  class Full extends MemoryCache {
    async put() { throw Error('quota') }
  }
  const b = new Bridge({ cache: new Full() })
  const [p, g] = await b.run([storage(1, 3, 'k', new Uint8Array([4])), storage(2, 2, 'k')])
  expect([p.status, g.status]).toEqual([2, 1])
})

// Every blood_alloc replaces the buffer and blood_free poisons the block, so stale
// views and views kept past the free both show up.
function growingWasm(extra) {
  let mem = new ArrayBuffer(64 * 1024)
  const e = {
    get memory() { return { buffer: mem } },
    blood_alloc() { mem = new ArrayBuffer(mem.byteLength * 2); return 1024 },
    blood_free(ptr, size) { new Uint8Array(mem, ptr, size).fill(0xee) },
    ...extra,
  }
  return e
}

test('deliverReplies survives memory.grow inside blood_alloc', async () => {
  const got = []
  const e = growingWasm({
    nx_reply(handle, id, status, ptr, len) { got.push(Array.from(new Uint8Array(e.memory.buffer, ptr, len))); return 1 },
  })
  await deliverReplies(e, 1n, [{ id: 9, status: 0, data: new Uint8Array([5, 6, 7]) }])
  expect(got).toEqual([[5, 6, 7]])
})

test('takeRequests survives memory.grow and returns data that outlives the free', () => {
  const r = storage(3, 3, 'k', new Uint8Array([9, 8]))
  const record = encodeRequestForTest(r)
  const e = growingWasm({
    nx_requests_len: () => record.length,
    nx_take_requests(handle, ptr, len) { new Uint8Array(e.memory.buffer, ptr, len).set(record); return len },
  })
  expect(takeRequests(e, 1n)).toEqual([r])
})
