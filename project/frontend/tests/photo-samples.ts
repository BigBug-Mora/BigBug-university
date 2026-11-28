import { deflateSync } from "node:zlib";

function chunk(type: string, data: Buffer) {
  const label = Buffer.from(type);
  let crc = 0xffffffff;
  for (const byte of Buffer.concat([label, data])) {
    crc ^= byte;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
  }
  const size = Buffer.alloc(4), checksum = Buffer.alloc(4);
  size.writeUInt32BE(data.length);
  checksum.writeUInt32BE((crc ^ 0xffffffff) >>> 0);
  return Buffer.concat([size, label, data, checksum]);
}

/** Deterministic, valid RGB raster with visible stripes and no external assets. */
export function photoSample(name: string, color: [number, number, number]) {
  const width = 640, height = 480;
  const pixels = Buffer.alloc((width * 3 + 1) * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const offset = y * (width * 3 + 1) + 1 + x * 3;
      color.forEach((value, channel) => { pixels[offset + channel] = Math.min(255, value + (Math.floor(x / 80) % 2) * 15); });
    }
  }
  const header = Buffer.alloc(13);
  header.writeUInt32BE(width); header.writeUInt32BE(height, 4); header[8] = 8; header[9] = 2;
  return { name, mimeType: "image/png", buffer: Buffer.concat([
    Buffer.from("89504e470d0a1a0a", "hex"), chunk("IHDR", header), chunk("IDAT", deflateSync(pixels)), chunk("IEND", Buffer.alloc(0)),
  ]) };
}
