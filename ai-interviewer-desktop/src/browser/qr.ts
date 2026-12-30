/**
 * A QR code as an SVG path, for the phone step: what the desktop's Rust draws with `qrcodegen`.
 * Byte mode at error correction level M, versions 1 to 10 (213 bytes), which is far more than the
 * pairing link needs. ISO/IEC 18004; `qr.test.ts` compares whole codes with another library's.
 */

export interface QrView {
  size: number;
  path: string;
}

/** White space around the code, in modules (the standard's quiet zone). */
const QUIET = 4;
/** Level M, by version: data bytes in all, error correction bytes of a block, blocks. */
const VERSIONS: readonly (readonly [data: number, ecc: number, blocks: number])[] = [
  [16, 10, 1],
  [28, 16, 1],
  [44, 26, 1],
  [64, 18, 2],
  [86, 24, 2],
  [108, 16, 4],
  [124, 18, 4],
  [154, 22, 4],
  [182, 22, 5],
  [216, 26, 5],
];
const ALIGNMENT: readonly (readonly number[])[] = [
  [],
  [6, 18],
  [6, 22],
  [6, 26],
  [6, 30],
  [6, 34],
  [6, 22, 38],
  [6, 24, 42],
  [6, 26, 46],
  [6, 28, 50],
];

function multiply(a: number, b: number): number {
  let product = 0;
  for (let bit = 7; bit >= 0; bit -= 1) {
    product = (product << 1) ^ ((product >>> 7) * 0x11d);
    product ^= ((b >>> bit) & 1) * a;
  }
  return product;
}

function correction(data: readonly number[], length: number): number[] {
  const divisor = new Array<number>(length).fill(0);
  divisor[length - 1] = 1;
  let root = 1;
  for (let i = 0; i < length; i += 1) {
    for (let j = 0; j < length; j += 1) {
      divisor[j] = multiply(divisor[j] ?? 0, root) ^ (divisor[j + 1] ?? 0);
    }
    root = multiply(root, 2);
  }
  const rest = new Array<number>(length).fill(0);
  for (const byte of data) {
    const factor = byte ^ (rest.shift() ?? 0);
    rest.push(0);
    divisor.forEach((value, index) => {
      rest[index] = (rest[index] ?? 0) ^ multiply(value, factor);
    });
  }
  return rest;
}

/** The version and the bytes of the code, corrections included, in the order they are drawn. */
export function codewords(text: string): { version: number; words: number[] } {
  const bytes = new TextEncoder().encode(text);
  const version = VERSIONS.findIndex(([data], index) => {
    const lengthBits = index + 1 < 10 ? 8 : 16;
    return bytes.length * 8 + 4 + lengthBits <= data * 8;
  });
  const about = VERSIONS[version];
  if (!about) throw new Error("the text is too long for a QR code");
  const [capacity, ecc, blocks] = about;
  const bits: number[] = [];
  const add = (value: number, length: number) => {
    for (let bit = length - 1; bit >= 0; bit -= 1) bits.push((value >>> bit) & 1);
  };
  add(0b0100, 4);
  add(bytes.length, version + 1 < 10 ? 8 : 16);
  for (const byte of bytes) add(byte, 8);
  add(0, Math.min(4, capacity * 8 - bits.length));
  add(0, (8 - (bits.length % 8)) % 8);
  for (let pad = 0xec; bits.length < capacity * 8; pad ^= 0xec ^ 0x11) add(pad, 8);
  const data: number[] = [];
  for (let at = 0; at < bits.length; at += 8) {
    data.push(bits.slice(at, at + 8).reduce((byte, bit) => (byte << 1) | bit, 0));
  }
  // The last blocks are one byte longer when the data doesn't divide evenly.
  const short = Math.floor(capacity / blocks);
  const longer = capacity % blocks;
  const parts: number[][] = [];
  let at = 0;
  for (let block = 0; block < blocks; block += 1) {
    const length = short + (block >= blocks - longer ? 1 : 0);
    parts.push(data.slice(at, at + length));
    at += length;
  }
  const corrections = parts.map((part) => correction(part, ecc));
  const words: number[] = [];
  for (const [set, length] of [
    [parts, short + 1],
    [corrections, ecc],
  ] as const) {
    for (let index = 0; index < length; index += 1) {
      for (const part of set) {
        const word = part[index];
        if (word !== undefined) words.push(word);
      }
    }
  }
  return { version: version + 1, words };
}

const MASKS: readonly ((x: number, y: number) => boolean)[] = [
  (x, y) => (x + y) % 2 === 0,
  (_x, y) => y % 2 === 0,
  (x) => x % 3 === 0,
  (x, y) => (x + y) % 3 === 0,
  (x, y) => (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0,
  (x, y) => ((x * y) % 2) + ((x * y) % 3) === 0,
  (x, y) => (((x * y) % 2) + ((x * y) % 3)) % 2 === 0,
  (x, y) => (((x + y) % 2) + ((x * y) % 3)) % 2 === 0,
];

class Grid {
  readonly size: number;
  readonly dark: boolean[][];
  private readonly fixed: boolean[][];

  constructor(private readonly version: number) {
    this.size = version * 4 + 17;
    const empty = () => Array.from({ length: this.size }, () => new Array(this.size).fill(false));
    this.dark = empty();
    this.fixed = empty();
    this.patterns();
  }

  at(x: number, y: number): boolean {
    return this.dark[y]?.[x] ?? false;
  }

  private set(x: number, y: number, dark: boolean, fixed = true): void {
    const row = this.dark[y];
    const marks = this.fixed[y];
    if (!row || !marks || x < 0 || x >= this.size) return;
    row[x] = dark;
    if (fixed) marks[x] = true;
  }

  private patterns(): void {
    const { size } = this;
    for (let i = 0; i < size; i += 1) {
      this.set(6, i, i % 2 === 0);
      this.set(i, 6, i % 2 === 0);
    }
    for (const [cx, cy] of [
      [3, 3],
      [size - 4, 3],
      [3, size - 4],
    ] as const) {
      for (let dy = -4; dy <= 4; dy += 1) {
        for (let dx = -4; dx <= 4; dx += 1) {
          const far = Math.max(Math.abs(dx), Math.abs(dy));
          this.set(cx + dx, cy + dy, far !== 2 && far !== 4);
        }
      }
    }
    const places = ALIGNMENT[this.version - 1] ?? [];
    const last = places.length - 1;
    places.forEach((cy, row) => {
      places.forEach((cx, column) => {
        const corner =
          (row === 0 && (column === 0 || column === last)) || (row === last && column === 0);
        if (corner) return;
        for (let dy = -2; dy <= 2; dy += 1) {
          for (let dx = -2; dx <= 2; dx += 1) {
            this.set(cx + dx, cy + dy, Math.max(Math.abs(dx), Math.abs(dy)) !== 1);
          }
        }
      });
    });
    this.format(0);
    if (this.version >= 7) {
      let rest = this.version;
      for (let i = 0; i < 12; i += 1) rest = (rest << 1) ^ ((rest >>> 11) * 0x1f25);
      const bits = (this.version << 12) | rest;
      for (let i = 0; i < 18; i += 1) {
        const dark = ((bits >>> i) & 1) === 1;
        const far = size - 11 + (i % 3);
        const near = Math.floor(i / 3);
        this.set(far, near, dark);
        this.set(near, far, dark);
      }
    }
  }

  /** The two copies of the level and the mask. Level M's own bits are 00. */
  format(mask: number): void {
    let rest = mask;
    for (let i = 0; i < 10; i += 1) rest = (rest << 1) ^ ((rest >>> 9) * 0x537);
    const bits = ((mask << 10) | rest) ^ 0x5412;
    const bit = (index: number) => ((bits >>> index) & 1) === 1;
    for (let i = 0; i <= 5; i += 1) this.set(8, i, bit(i));
    this.set(8, 7, bit(6));
    this.set(8, 8, bit(7));
    this.set(7, 8, bit(8));
    for (let i = 9; i < 15; i += 1) this.set(14 - i, 8, bit(i));
    for (let i = 0; i < 8; i += 1) this.set(this.size - 1 - i, 8, bit(i));
    for (let i = 8; i < 15; i += 1) this.set(8, this.size - 15 + i, bit(i));
    this.set(8, this.size - 8, true);
  }

  write(words: readonly number[]): void {
    let index = 0;
    for (let right = this.size - 1; right >= 1; right -= 2) {
      if (right === 6) right = 5;
      for (let step = 0; step < this.size; step += 1) {
        for (let side = 0; side < 2; side += 1) {
          const x = right - side;
          const up = ((right + 1) & 2) === 0;
          const y = up ? this.size - 1 - step : step;
          if (this.fixed[y]?.[x]) continue;
          const word = words[index >>> 3] ?? 0;
          this.set(x, y, ((word >>> (7 - (index & 7))) & 1) === 1, false);
          index += 1;
        }
      }
    }
  }

  mask(mask: number): void {
    const flips = MASKS[mask];
    if (!flips) return;
    for (let y = 0; y < this.size; y += 1) {
      for (let x = 0; x < this.size; x += 1) {
        if (!this.fixed[y]?.[x] && flips(x, y)) this.set(x, y, !this.at(x, y), false);
      }
    }
  }

  /** How hard it is to scan, by the standard's four rules: lower is better. */
  penalty(): number {
    const { size } = this;
    let total = 0;
    let dark = 0;
    const lines: string[] = [];
    for (let i = 0; i < size; i += 1) {
      let row = "";
      let column = "";
      for (let j = 0; j < size; j += 1) {
        row += this.at(j, i) ? "1" : "0";
        column += this.at(i, j) ? "1" : "0";
        if (this.at(j, i)) dark += 1;
        const same = this.at(j, i);
        const inside = i + 1 < size && j + 1 < size;
        if (
          inside &&
          this.at(j + 1, i) === same &&
          this.at(j, i + 1) === same &&
          this.at(j + 1, i + 1) === same
        ) {
          total += 3;
        }
      }
      lines.push(row, column);
    }
    for (const line of lines) {
      for (const run of line.match(/0{5,}|1{5,}/g) ?? []) total += run.length - 2;
      for (const finder of ["10111010000", "00001011101"]) {
        for (let at = line.indexOf(finder); at !== -1; at = line.indexOf(finder, at + 1)) {
          total += 40;
        }
      }
    }
    const share = (dark * 100) / (size * size);
    return total + Math.floor(Math.abs(share - 50) / 5) * 10;
  }
}

/** The dark modules, row by row. `mask` is chosen by the standard's rules unless it is given. */
export function qrModules(text: string, mask?: number): boolean[][] {
  const { version, words } = codewords(text);
  const drawn = (chosen: number) => {
    const grid = new Grid(version);
    grid.write(words);
    grid.mask(chosen);
    grid.format(chosen);
    return grid;
  };
  if (mask !== undefined) return drawn(mask).dark;
  const all = MASKS.map((_, index) => drawn(index)).map((grid) => ({
    grid,
    penalty: grid.penalty(),
  }));
  const best = all.reduce((a, b) => (b.penalty < a.penalty ? b : a));
  return best.grid.dark;
}

export function qrView(text: string): QrView {
  const modules = qrModules(text);
  let path = "";
  modules.forEach((row, y) => {
    row.forEach((dark, x) => {
      if (dark) path += `M${x + QUIET} ${y + QUIET}h1v1h-1z`;
    });
  });
  return { size: modules.length + 2 * QUIET, path };
}
