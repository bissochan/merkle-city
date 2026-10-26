/**
 * The merkle root exactly as `merkle-city` computes it (docs/merkle-spec.md):
 * leaf `sha256(0x00 || payload)`, node `sha256(0x01 || left || right)`, levels paired from
 * the left with an unpaired last node promoted unchanged.
 */

const encoder = new TextEncoder();

async function sha256(...parts: Uint8Array[]): Promise<Uint8Array> {
  const size = parts.reduce((n, p) => n + p.length, 0);
  const data = new Uint8Array(size);
  let at = 0;
  for (const part of parts) {
    data.set(part, at);
    at += part.length;
  }
  return new Uint8Array(await crypto.subtle.digest('SHA-256', data));
}

const LEAF = new Uint8Array([0]);
const NODE = new Uint8Array([1]);

export function hex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

export function leafHash(payload: Uint8Array): Promise<Uint8Array> {
  return sha256(LEAF, payload);
}

export async function merkleRoot(leaves: Uint8Array[]): Promise<Uint8Array> {
  if (!leaves.length) throw new Error('a merkle tree needs at least one leaf');
  let level = leaves;
  while (level.length > 1) {
    const next: Uint8Array[] = [];
    for (let i = 0; i + 1 < level.length; i += 2) next.push(await sha256(NODE, level[i], level[i + 1]));
    if (level.length % 2) next.push(level[level.length - 1]);
    level = next;
  }
  return level[0];
}

/** One leaf per line: `\n`, `\r\n` and `\r` end a line; empty lines are skipped. */
export function lineLeaves(text: string): Promise<Uint8Array[]> {
  const lines = text.split(/\r\n|\n|\r/).filter((line) => line !== '');
  return Promise.all(lines.map((line) => leafHash(encoder.encode(line))));
}

function compareBytes(a: Uint8Array, b: Uint8Array): number {
  for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] - b[i];
  return a.length - b.length;
}

export interface NamedFile {
  /** The path relative to the folder that was picked, with `/` separators. */
  path: string;
  bytes(): Promise<Uint8Array>;
}

/** One leaf per file: `u32be(len(path)) || path || content`, ordered by the path's bytes. */
export async function fileLeaves(files: NamedFile[]): Promise<Uint8Array[]> {
  const named = files.map((file) => ({ file, path: encoder.encode(file.path) }));
  named.sort((a, b) => compareBytes(a.path, b.path));
  const leaves: Uint8Array[] = [];
  for (const { file, path } of named) {
    const length = new Uint8Array(4);
    new DataView(length.buffer).setUint32(0, path.length);
    leaves.push(await leafHash(concat(length, path, await file.bytes())));
  }
  return leaves;
}

function concat(...parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}
