// Local ZIP reader for the two-file form. The archive is never sent to the server.
const MIB = 1024 * 1024;
const MAX_ZIP = 1024 * MIB;
const MAX_ENTRIES = 2000;
const MAX_DIRECTORY = 2 * MIB;
const utf8 = new TextDecoder("utf-8", {fatal: true, ignoreBOM: true});
const CRC = Uint32Array.from({length: 256}, (_, b) => {
  for (let bit = 0; bit < 8; bit++) b = (b >>> 1) ^ ((b & 1) ? 0xedb88320 : 0);
  return b >>> 0;
});

function invalid() {
  return new Error("ZIP을 읽을 수 없습니다. 암호가 없는 일반 ZIP으로 다시 압축해 주세요.");
}

function asciiPath(bytes) {
  let path;
  try { path = utf8.decode(bytes).normalize("NFC"); }
  catch { throw new Error("ZIP 파일명이 깨져 있습니다. UTF-8로 다시 압축해 주세요."); }
  const parts = path.replace(/\/$/, "").split("/");
  if (path.length > 512 || /[\\:\u0000-\u001f\u007f]/u.test(path) || parts.length > 8 ||
      parts.some(part => !part || part === "." || part === "..")) throw invalid();
  return path;
}

async function slice(blob, start, size) {
  if (start < 0 || size < 0 || start + size > blob.size) throw invalid();
  return new DataView(await blob.slice(start, start + size).arrayBuffer());
}

function endRecord(tail) {
  for (let i = tail.byteLength - 22; i >= 0; i--) {
    if (tail.getUint32(i, true) === 0x06054b50 &&
        i + 22 + tail.getUint16(i + 20, true) === tail.byteLength) return i;
  }
  throw invalid();
}

function fileEntry(view, offset, directoryOffset) {
  if (offset + 46 > view.byteLength || view.getUint32(offset, true) !== 0x02014b50) throw invalid();
  const flags = view.getUint16(offset + 8, true);
  const method = view.getUint16(offset + 10, true);
  const crc = view.getUint32(offset + 16, true);
  const compressed = view.getUint32(offset + 20, true);
  const size = view.getUint32(offset + 24, true);
  const nameBytes = view.getUint16(offset + 28, true);
  const extraBytes = view.getUint16(offset + 30, true);
  const commentBytes = view.getUint16(offset + 32, true);
  const mode = view.getUint32(offset + 38, true) >>> 16;
  const local = view.getUint32(offset + 42, true);
  const next = offset + 46 + nameBytes + extraBytes + commentBytes;
  if ((flags & ~0x080e) || ![0, 8].includes(method) || view.getUint16(offset + 34, true) ||
      (mode & 0xf000) === 0xa000 || nameBytes < 1 || nameBytes > 2048 || next > view.byteLength ||
      local + 30 + nameBytes + compressed > directoryOffset ||
      size === 0xffffffff || (method === 0 && size !== compressed)) throw invalid();
  const rawName = new Uint8Array(view.buffer, offset + 46, nameBytes);
  const path = asciiPath(rawName);
  return [{path, rawName, flags, method, crc, size, compressed, local}, next];
}

function indexGroups(entries) {
  const folders = new Map(), sources = new Map();
  for (const entry of entries) {
    if (entry.path.endsWith("/")) continue;
    const parts = entry.path.split("/");
    const name = parts.pop();
    if (parts[0] === "__MACOSX" || !/\.(hwpx|png)$/i.test(name)) continue;
    const parent = parts.join("/");
    let group = folders.get(parent);
    if (!group) folders.set(parent, group = {name: parent, sources: [], pictures: new Map()});
    const member = {...entry, name};
    if (/\.png$/i.test(name)) group.pictures.set(name.slice(0, -4) + ".png", member);
    else {
      group.sources.push(member);
      if (!sources.has(name)) sources.set(name, []);
      sources.get(name).push({member, group});
    }
  }
  return sources;
}

export async function readExternalAiArchive(blob) {
  if (blob.size < 22 || blob.size > MAX_ZIP) throw invalid();
  const tailOffset = Math.max(0, blob.size - 65557);
  const tail = await slice(blob, tailOffset, blob.size - tailOffset);
  const end = endRecord(tail);
  const count = tail.getUint16(end + 10, true);
  const size = tail.getUint32(end + 12, true);
  const offset = tail.getUint32(end + 16, true);
  if (tail.getUint16(end + 4, true) || tail.getUint16(end + 6, true) ||
      tail.getUint16(end + 8, true) !== count || !count || count > MAX_ENTRIES ||
      size > MAX_DIRECTORY || offset + size !== tailOffset + end) throw invalid();
  const directory = await slice(blob, offset, size);
  const seen = new Set(), offsets = new Set(), entries = [];
  let cursor = 0;
  for (let n = 0; n < count; n++) {
    const [entry, next] = fileEntry(directory, cursor, offset);
    const key = entry.path.replace(/\/$/, "").toLowerCase();
    if (seen.has(key) || offsets.has(entry.local)) throw invalid();
    seen.add(key);
    offsets.add(entry.local);
    entries.push(entry);
    cursor = next;
  }
  if (cursor !== size) throw invalid();
  return {blob, directoryOffset: offset, sources: indexGroups(entries)};
}

export function externalAiArchiveSource(archive, filename) {
  const matches = archive.sources.get(filename) || [];
  if (!matches.length) throw new Error("ZIP에 엑셀과 같은 이름의 한글 파일이 없습니다.");
  if (matches.length !== 1) throw new Error("ZIP에 같은 이름의 한글 파일이 여러 개 있습니다.");
  const [source] = matches;
  if (!source.group.name || source.group.sources.length !== 1) {
    throw new Error("문항마다 폴더를 따로 만들고 그 안에 한글 파일 한 개만 넣어 주세요.");
  }
  return source;
}

export function externalAiArchivePictures(source, slots) {
  const stem = source.member.name.slice(0, -5);
  const expected = slots.map((slot) => {
    if (slots.length === 1) return stem + ".png";
    return stem + "_" + (slot.label ? slot.label.slice(1, -1) : slot.ordinal) + ".png";
  });
  const pictures = source.group.pictures;
  if (new Set(expected).size !== expected.length || pictures.size !== expected.length ||
      expected.some(name => !pictures.has(name))) {
    throw new Error(expected.length ? "같은 폴더에 그림을 다음 이름으로 넣어 주세요: " + expected.join(", ")
      : "이 문항에는 그림 칸이 없으니 폴더에 PNG를 넣지 마세요.");
  }
  return expected.map(name => pictures.get(name));
}

function updateCrc(crc, bytes) {
  for (const value of bytes) crc = (crc >>> 8) ^ CRC[(crc ^ value) & 255];
  return crc;
}

export async function readExternalAiMember(archive, entry, maximum, type) {
  if (entry.size < 8 || entry.size > maximum || entry.compressed > maximum + 65536) {
    throw new Error(entry.name + " 파일의 크기 제한을 확인해 주세요.");
  }
  const {blob, directoryOffset} = archive;
  const header = await slice(blob, entry.local, 30);
  const nameLength = header.getUint16(26, true);
  const start = entry.local + 30 + nameLength + header.getUint16(28, true);
  if (header.getUint32(0, true) !== 0x04034b50 ||
      header.getUint16(6, true) !== entry.flags || header.getUint16(8, true) !== entry.method ||
      nameLength !== entry.rawName.length || start + entry.compressed > directoryOffset ||
      (!(entry.flags & 8) && (header.getUint32(14, true) !== entry.crc ||
        header.getUint32(18, true) !== entry.compressed || header.getUint32(22, true) !== entry.size))) {
    throw invalid();
  }
  const name = await slice(blob, entry.local + 30, nameLength);
  if (!entry.rawName.every((value, index) => value === name.getUint8(index))) throw invalid();
  let stream = blob.slice(start, start + entry.compressed).stream();
  if (entry.method === 8) {
    try { stream = stream.pipeThrough(new DecompressionStream("deflate-raw")); }
    catch { throw new Error("이 브라우저에서 ZIP을 읽을 수 없습니다. 최신 Chrome에서 다시 시도해 주세요."); }
  }
  const reader = stream.getReader();
  const chunks = [];
  let bytes = 0, crc = 0xffffffff;
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      bytes += value.length;
      if (bytes > entry.size) throw invalid();
      crc = updateCrc(crc, value);
      chunks.push(value);
    }
    if (bytes !== entry.size || ((crc ^ 0xffffffff) >>> 0) !== entry.crc) throw invalid();
  } catch {
    await reader.cancel().catch(() => {});
    throw invalid();
  } finally {
    reader.releaseLock();
  }
  return new File(chunks, entry.name, {type});
}
