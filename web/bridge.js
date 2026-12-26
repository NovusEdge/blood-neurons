// Host I/O for the Blood app. It holds no app logic: no cache policy, no retries, no search.
//
// Wire: the app's outbox (apps/web/exports.blood) is a run of records, little-endian, each padded to
// 4 bytes: [u32 id][u8 kind][u8 0][u16 0][u32 url_len][url][u64 offset][u64 length].
// Kind 1 is a range fetch; length 0 fetches the whole file. A reply is {id, status, data} with
// status 0 ok, 1 not found, 2 failed.

const dec = new TextDecoder('utf-8', { fatal: true })
const enc = new TextEncoder()

export function parseRequests(u8) {
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength)
  const out = []
  let at = 0
  while (at < u8.byteLength) {
    const id = dv.getUint32(at, true), kind = dv.getUint8(at + 4), urlLen = dv.getUint32(at + 8, true)
    const url = dec.decode(u8.subarray(at + 12, at + 12 + urlLen))
    let p = at + 12 + urlLen
    const offset = dv.getBigUint64(p, true), length = dv.getBigUint64(p + 8, true)
    p += 16
    out.push({ id, kind, url, offset, length })
    at = (p + 3) & ~3
  }
  return out
}

export function encodeRequestForTest({ id, kind, url, offset, length }) {
  const u = enc.encode(url)
  const n = (12 + u.length + 16 + 3) & ~3
  const b = new Uint8Array(n), dv = new DataView(b.buffer)
  dv.setUint32(0, id, true); dv.setUint8(4, kind); dv.setUint32(8, u.length, true)
  b.set(u, 12); dv.setBigUint64(12 + u.length, offset, true); dv.setBigUint64(20 + u.length, length, true)
  return b
}

export class Bridge {
  constructor(fetchImpl = (...a) => fetch(...a)) { this.fetch = fetchImpl }
  async run(requests) { return Promise.all(requests.map(r => this.one(r))) }
  async one(r) {
    try {
      if (r.kind !== 1) return { id: r.id, status: 2, data: new Uint8Array(0) }
      const headers = r.length > 0n ? { Range: `bytes=${r.offset}-${r.offset + r.length - 1n}` } : {}
      const res = await this.fetch(r.url, { headers })
      if (res.status === 404) return { id: r.id, status: 1, data: new Uint8Array(0) }
      if (!res.ok) return { id: r.id, status: 2, data: new Uint8Array(0) }
      return { id: r.id, status: 0, data: new Uint8Array(await res.arrayBuffer()) }
    } catch {
      return { id: r.id, status: 2, data: new Uint8Array(0) }
    }
  }
}
