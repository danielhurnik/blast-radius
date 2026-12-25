// Puts PNG pictures of the same size into one animated PNG. Browsers and GitHub play it like a GIF, in full colour.
import { crc32 } from 'node:zlib';

const SIGNATURE = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

/** `frames`: `{ png: Buffer, ms: number }[]` */
export function animate(frames) {
  const pictures = frames.map(({ png }) => read(png));
  const { header } = pictures[0];
  if (pictures.some((picture) => !picture.header.equals(header))) throw new Error('All pictures need the same size and format.');

  let sequence = 0;
  const parts = [SIGNATURE, chunk('IHDR', header), chunk('acTL', numbers(frames.length, 0))];
  pictures.forEach(({ pixels }, index) => {
    const size = header.subarray(0, 8);
    const delay = Buffer.alloc(6); // numerator and denominator of seconds, then how to clear and how to draw: neither
    delay.writeUInt16BE(Math.round(frames[index].ms / 10), 0);
    delay.writeUInt16BE(100, 2);
    parts.push(chunk('fcTL', Buffer.concat([numbers(sequence++), size, numbers(0, 0), delay])));
    if (index === 0) parts.push(chunk('IDAT', pixels));
    else parts.push(chunk('fdAT', Buffer.concat([numbers(sequence++), pixels])));
  });
  return Buffer.concat([...parts, chunk('IEND', Buffer.alloc(0))]);
}

function read(png) {
  if (!png.subarray(0, 8).equals(SIGNATURE)) throw new Error('This is not a PNG picture.');
  const found = { IHDR: [], IDAT: [] };
  for (let at = 8; at < png.length; ) {
    const length = png.readUInt32BE(at);
    const type = png.toString('latin1', at + 4, at + 8);
    found[type]?.push(png.subarray(at + 8, at + 8 + length));
    at += length + 12;
  }
  return { header: found.IHDR[0], pixels: Buffer.concat(found.IDAT) };
}

function chunk(type, data) {
  const body = Buffer.concat([Buffer.from(type, 'latin1'), data]);
  return Buffer.concat([numbers(data.length), body, numbers(crc32(body))]);
}

function numbers(...values) {
  const bytes = Buffer.alloc(4 * values.length);
  values.forEach((value, index) => bytes.writeUInt32BE(value, 4 * index));
  return bytes;
}
