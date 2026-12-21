/**
 * 纯本地离线 ISO/IEC 18004 二维码矩阵生成器 (Version 1~5, ECC Level L, Byte Mode)
 * 零第三方网络请求、零外部依赖，供局域网/公网 IPv6 访问链接即时生成手机扫码 SVG。
 */

interface QrVersionSpec {
  ver: number
  size: number
  dataCodewords: number
  ecCodewords: number
  align: number[]
}

const QR_SPECS: QrVersionSpec[] = [
  { ver: 1, size: 21, dataCodewords: 19, ecCodewords: 7, align: [] },
  { ver: 2, size: 25, dataCodewords: 34, ecCodewords: 10, align: [6, 18] },
  { ver: 3, size: 29, dataCodewords: 55, ecCodewords: 15, align: [6, 22] },
  { ver: 4, size: 33, dataCodewords: 80, ecCodewords: 20, align: [6, 26] },
  { ver: 5, size: 37, dataCodewords: 108, ecCodewords: 26, align: [6, 30] },
]

function gfMul(a: number, b: number): number {
  let p = 0
  let x = a
  let y = b
  for (let i = 0; i < 8; i++) {
    if (y & 1) p ^= x
    const hi = x & 0x80
    x = (x << 1) & 0xff
    if (hi) x ^= 0x1d // x^8 + x^4 + x^3 + x^2 + 1 (0x11d)
    y >>= 1
  }
  return p
}

function rsGeneratorPoly(degree: number): number[] {
  let poly = [1]
  let root = 1
  for (let i = 0; i < degree; i++) {
    const next = new Array(poly.length + 1).fill(0)
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j]
      next[j + 1] ^= gfMul(poly[j], root)
    }
    poly = next
    root = gfMul(root, 2)
  }
  return poly
}

function rsComputeRemainder(data: number[], ecLen: number): number[] {
  const gen = rsGeneratorPoly(ecLen)
  const rem = new Array(ecLen).fill(0)
  for (const byte of data) {
    const factor = byte ^ rem[0]
    rem.shift()
    rem.push(0)
    for (let i = 0; i < ecLen; i++) {
      rem[i] ^= gfMul(gen[i + 1], factor)
    }
  }
  return rem
}

function computeFormatBits(eccBits: number, mask: number): number {
  const data = ((eccBits & 0x3) << 3) | (mask & 0x7)
  let rem = data << 10
  for (let i = 14; i >= 10; i--) {
    if ((rem >> i) & 1) {
      rem ^= 0x537 << (i - 10)
    }
  }
  return (((data << 10) | rem) ^ 0x5412) & 0x7fff
}

export function encodeQrMatrix(text: string): boolean[][] | null {
  const bytes = Array.from(new TextEncoder().encode(text))
  const spec = QR_SPECS.find((s) => bytes.length + 2 <= s.dataCodewords)
  if (!spec) return null

  // 1. Construct Byte-mode bit stream (0100 + 8-bit length + payload + terminator + 0xEC/0x11 pad)
  const bits: number[] = []
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) bits.push((val >> i) & 1)
  }
  pushBits(0b0100, 4)
  pushBits(bytes.length, 8)
  for (const b of bytes) pushBits(b, 8)

  const maxBits = spec.dataCodewords * 8
  const term = Math.min(4, maxBits - bits.length)
  pushBits(0, term)
  while (bits.length % 8 !== 0) bits.push(0)

  const dataWords: number[] = []
  for (let i = 0; i < bits.length; i += 8) {
    let w = 0
    for (let j = 0; j < 8; j++) w = (w << 1) | bits[i + j]
    dataWords.push(w)
  }
  let padToggle = true
  while (dataWords.length < spec.dataCodewords) {
    dataWords.push(padToggle ? 0xec : 0x11)
    padToggle = !padToggle
  }

  const ecWords = rsComputeRemainder(dataWords, spec.ecCodewords)
  const allCodewords = [...dataWords, ...ecWords]

  // 2. Initialize module grid & function-pattern reservation map
  const N = spec.size
  const modules: boolean[][] = Array.from({ length: N }, () => new Array(N).fill(false))
  const isFunc: boolean[][] = Array.from({ length: N }, () => new Array(N).fill(false))

  const setFunc = (r: number, c: number, dark: boolean) => {
    if (r >= 0 && r < N && c >= 0 && c < N) {
      modules[r][c] = dark
      isFunc[r][c] = true
    }
  }

  const drawFinder = (top: number, left: number) => {
    for (let dr = -1; dr <= 7; dr++) {
      for (let dc = -1; dc <= 7; dc++) {
        const inOuter = dr >= 0 && dr <= 6 && dc >= 0 && dc <= 6
        const onBorder = dr === 0 || dr === 6 || dc === 0 || dc === 6
        const inCore = dr >= 2 && dr <= 4 && dc >= 2 && dc <= 4
        setFunc(top + dr, left + dc, inOuter && (onBorder || inCore))
      }
    }
  }
  drawFinder(0, 0)
  drawFinder(0, N - 7)
  drawFinder(N - 7, 0)

  // Timing patterns
  for (let i = 8; i < N - 8; i++) {
    setFunc(6, i, i % 2 === 0)
    setFunc(i, 6, i % 2 === 0)
  }

  // Alignment patterns
  for (const ar of spec.align) {
    for (const ac of spec.align) {
      if ((ar === 6 && ac === 6) || (ar === 6 && ac === N - 7) || (ar === N - 7 && ac === 6)) {
        continue
      }
      for (let dr = -2; dr <= 2; dr++) {
        for (let dc = -2; dc <= 2; dc++) {
          const dark = Math.max(Math.abs(dr), Math.abs(dc)) !== 1
          setFunc(ar + dr, ac + dc, dark)
        }
      }
    }
  }

  // Reserve format info slots & dark module
  for (let i = 0; i <= 8; i++) {
    if (i !== 6) {
      setFunc(8, i, false)
      setFunc(i, 8, false)
    }
    if (i < 8) {
      setFunc(8, N - 1 - i, false)
      if (i < 7) setFunc(N - 1 - i, 8, false)
    }
  }
  setFunc(N - 8, 8, true)

  // 3. Zig-zag data placement + Mask 0 ((r + c) % 2 === 0)
  let bitIdx = 0
  const totalPayloadBits = allCodewords.length * 8
  let upward = true
  for (let right = N - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5
    for (let step = 0; step < N; step++) {
      const r = upward ? N - 1 - step : step
      for (let dx = 0; dx < 2; dx++) {
        const c = right - dx
        if (!isFunc[r][c]) {
          let dark = false
          if (bitIdx < totalPayloadBits) {
            const byte = allCodewords[bitIdx >> 3]
            dark = ((byte >> (7 - (bitIdx & 7))) & 1) === 1
            bitIdx++
          }
          if ((r + c) % 2 === 0) dark = !dark
          modules[r][c] = dark
        }
      }
    }
    upward = !upward
  }

  // 4. Write Format Information (ECC Level L = 0b01, Mask = 0)
  const fmt = computeFormatBits(0b01, 0)
  for (let i = 0; i <= 5; i++) setFunc(8, i, ((fmt >> i) & 1) === 1)
  setFunc(8, 7, ((fmt >> 6) & 1) === 1)
  setFunc(8, 8, ((fmt >> 7) & 1) === 1)
  setFunc(7, 8, ((fmt >> 8) & 1) === 1)
  for (let i = 9; i < 15; i++) setFunc(14 - i, 8, ((fmt >> i) & 1) === 1)

  for (let i = 0; i < 8; i++) setFunc(8, N - 1 - i, ((fmt >> i) & 1) === 1)
  for (let i = 8; i < 15; i++) setFunc(N - 15 + i, 8, ((fmt >> i) & 1) === 1)
  setFunc(N - 8, 8, true)

  return modules
}
