import { test, expect } from 'bun:test'
import { Bridge, parseRequests, encodeRequestForTest } from './bridge.js'

test('parses one range request', () => {
  const u8 = encodeRequestForTest({ id: 7, kind: 1, url: 'seg/0000.bin', offset: 100n, length: 100n })
  expect(parseRequests(u8)).toEqual([{ id: 7, kind: 1, url: 'seg/0000.bin', offset: 100n, length: 100n }])
})

test('parses consecutive records whose url needs padding', () => {
  const a = encodeRequestForTest({ id: 1, kind: 1, url: 'abc', offset: 0n, length: 1n })
  const b = encodeRequestForTest({ id: 2, kind: 1, url: 'z', offset: 5n, length: 6n })
  const both = new Uint8Array(a.length + b.length)
  both.set(a)
  both.set(b, a.length)
  expect(parseRequests(both).map(r => [r.id, r.url, r.offset])).toEqual([[1, 'abc', 0n], [2, 'z', 5n]])
})

test('range fetch sends a Range header and returns the bytes', async () => {
  const seen = []
  const fake = async (url, init) => { seen.push(init.headers.Range); return new Response(new Uint8Array(100).fill(9), { status: 206 }) }
  const out = await new Bridge(fake).run([{ id: 1, kind: 1, url: 'x', offset: 100n, length: 100n }])
  expect(seen).toEqual(['bytes=100-199'])
  expect(out[0].status).toBe(0)
  expect(out[0].data.length).toBe(100)
})
