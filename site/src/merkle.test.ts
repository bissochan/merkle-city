import { describe, expect, it } from 'vitest';
import { fileLeaves, hex, leafHash, lineLeaves, merkleRoot } from './merkle';

const fromHex = (s: string) => new Uint8Array((s.match(/../g) ?? []).map((b) => parseInt(b, 16)));

// The Certificate Transparency vectors of docs/merkle-spec.md, also checked in Python.
const PAYLOADS = ['', '00', '10', '2021', '3031', '40414243', '5051525354555657',
  '606162636465666768696a6b6c6d6e6f'];
const ROOTS = [
  '6e340b9cffb37a989ca544e6bb780a2c78901d3fb33738768511a30617afa01d',
  'fac54203e7cc696cf0dfcb42c92a1d9dbaf70ad9e621f4bd8d98662f00e3c125',
  'aeb6bcfe274b70a14fb067a5e5578264db0fa9b51af5e0ba159158f329e06e77',
  'd37ee418976dd95753c1c73862b9398fa2a2cf9b4ff0fdfe8b30cd95209614b7',
  '4e3bbb1f7b478dcfe71fb631631519a3bca12c9aefca1612bfce4c13a86264d4',
  '76e67dadbcdf1e10e1b74ddc608abd2f98dfb16fbce75277b5232a127f2087ef',
  'ddb89be403809e325750d3d263cd78929c2942b7942a34b77e122c9594a74c8c',
  '5dc9da79a70659a9ad559cb701ded9a2ab9d823aad2f4960cfe370eff4604328',
];

describe('merkle root', () => {
  it('matches the specification test vectors', async () => {
    const leaves = await Promise.all(PAYLOADS.map((p) => leafHash(fromHex(p))));
    for (let n = 1; n <= leaves.length; n++) {
      expect(hex(await merkleRoot(leaves.slice(0, n)))).toBe(ROOTS[n - 1]);
    }
  });

  it('splits lines on every terminator and skips empty ones', async () => {
    const a = await lineLeaves('alpha\r\nbeta\rgamma\n\n');
    const b = await lineLeaves('alpha\nbeta\ngamma');
    expect(a.map(hex)).toEqual(b.map(hex));
    expect(a).toHaveLength(3);
    // The same root as `merkle-city root` on these three lines.
    expect(hex(await merkleRoot(a))).toBe(
      '385da30f3917282c8939dff851957e519ab1846b1351a14c0adb3b11632742aa',
    );
  });

  it('orders files by the bytes of their path', async () => {
    const file = (path: string, text: string) => ({
      path,
      bytes: async () => new TextEncoder().encode(text),
    });
    const one = await fileLeaves([file('b.txt', 'B'), file('a/z.txt', 'Z'), file('a.txt', 'A')]);
    const two = await fileLeaves([file('a.txt', 'A'), file('a/z.txt', 'Z'), file('b.txt', 'B')]);
    expect(one.map(hex)).toEqual(two.map(hex));
  });
});
