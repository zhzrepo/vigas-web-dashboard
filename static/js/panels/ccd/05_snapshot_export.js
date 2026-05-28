function cloneCCDCanvasForSnapshot() {
  const webglCanvas = getCCDWebGLCanvas();
  const fallbackCanvas = getCCDFallbackCanvas();
  const overlayCanvas = getCCDOverlayCanvas();
  const sourceCanvas = isCCDWebGLRendererActive() ? webglCanvas : fallbackCanvas;
  if (!sourceCanvas) return null;

  const snapshotCanvas = document.createElement("canvas");
  snapshotCanvas.width = sourceCanvas.width;
  snapshotCanvas.height = sourceCanvas.height;
  const ctx = snapshotCanvas.getContext("2d");
  if (!ctx) return null;

  // WebGL is created with preserveDrawingBuffer=false for better live-frame
  // performance. Re-render the latest raw frame into the snapshot canvas so
  // Snap remains reliable even when the browser has already discarded the
  // WebGL drawing buffer after compositing.
  if (isCCDWebGLRendererActive() && ccdLastRaw && typeof renderCCDRawFrame2D === "function") {
    const meta = getCCDRenderableMeta();
    if (meta) {
      const {width: sourceWidth, height: sourceHeight} = getCCDFrameDimensions(meta);
      const visibleWindow = getCCDActiveZoomWindow(sourceWidth, sourceHeight);
      const range = getCCDActiveDisplayRange(ccdLastRaw, meta);
      const colormap = getCCDColormapName();
      const colormapLut = getCCDColormapLUT(colormap);
      if (renderCCDRawFrame2D(ccdLastRaw, meta, sourceWidth, sourceHeight, visibleWindow, range, colormap, colormapLut, snapshotCanvas, true)) {
        return snapshotCanvas;
      }
    }
  }

  ctx.drawImage(sourceCanvas, 0, 0);
  if (isCCDWebGLRendererActive() && overlayCanvas && !overlayCanvas.hidden) {
    ctx.drawImage(overlayCanvas, 0, 0);
  }
  return snapshotCanvas;
}

function getCCDSnapshotFilename() {
  const frameId = ccdLastMeta?.frame_id;
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const framePart = frameId === null || frameId === undefined ? "current" : `frame-${frameId}`;
  return `ccd_${framePart}_${stamp}.png`;
}

function canvasToPngBlob(canvas) {
  return new Promise((resolve, reject) => {
    canvas.toBlob(blob => {
      if (blob) resolve(blob);
      else reject(new Error("Failed to create PNG blob from canvas."));
    }, "image/png");
  });
}

function downloadCCDSnapshotBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function getCCDRawSnapshotFilename() {
  const frameId = ccdLastMeta?.frame_id;
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const framePart = frameId === null || frameId === undefined ? "current" : `frame-${frameId}`;
  return `ccd_raw_${framePart}_${stamp}.png`;
}

function writeCCDAscii(target, offset, textValue) {
  for (let i = 0; i < textValue.length; i += 1) {
    target[offset + i] = textValue.charCodeAt(i) & 0xff;
  }
}

function writeCCDUint32BE(target, offset, value) {
  const v = value >>> 0;
  target[offset] = (v >>> 24) & 0xff;
  target[offset + 1] = (v >>> 16) & 0xff;
  target[offset + 2] = (v >>> 8) & 0xff;
  target[offset + 3] = v & 0xff;
}

function getCCDCRC32Table() {
  if (getCCDCRC32Table.table) return getCCDCRC32Table.table;
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) {
      c = (c & 1) ? (0xedb88320 ^ (c >>> 1)) : (c >>> 1);
    }
    table[n] = c >>> 0;
  }
  getCCDCRC32Table.table = table;
  return table;
}

function getCCDCRC32(type, data) {
  const table = getCCDCRC32Table();
  let crc = 0xffffffff;
  for (let i = 0; i < type.length; i += 1) {
    crc = table[(crc ^ type.charCodeAt(i)) & 0xff] ^ (crc >>> 8);
  }
  for (let i = 0; i < data.length; i += 1) {
    crc = table[(crc ^ data[i]) & 0xff] ^ (crc >>> 8);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function getCCDAdler32(data) {
  let a = 1;
  let b = 0;
  const mod = 65521;
  for (let i = 0; i < data.length; i += 1) {
    a += data[i];
    b += a;
    if ((i & 0x0fff) === 0x0fff) {
      a %= mod;
      b %= mod;
    }
  }
  a %= mod;
  b %= mod;
  return ((b << 16) | a) >>> 0;
}

function deflateCCDStoredBlocks(data) {
  const blocks = [];
  let offset = 0;
  while (offset < data.length) {
    const length = Math.min(65535, data.length - offset);
    const finalBlock = offset + length >= data.length;
    const header = new Uint8Array(5);
    header[0] = finalBlock ? 0x01 : 0x00;
    header[1] = length & 0xff;
    header[2] = (length >>> 8) & 0xff;
    const nlen = (~length) & 0xffff;
    header[3] = nlen & 0xff;
    header[4] = (nlen >>> 8) & 0xff;
    blocks.push(header, data.subarray(offset, offset + length));
    offset += length;
  }
  const zlibLength = 2 + blocks.reduce((sum, block) => sum + block.length, 0) + 4;
  const out = new Uint8Array(zlibLength);
  out[0] = 0x78;
  out[1] = 0x01;
  let pos = 2;
  blocks.forEach(block => {
    out.set(block, pos);
    pos += block.length;
  });
  writeCCDUint32BE(out, pos, getCCDAdler32(data));
  return out;
}

function createCCDPNGChunk(type, data) {
  const chunk = new Uint8Array(12 + data.length);
  writeCCDUint32BE(chunk, 0, data.length);
  writeCCDAscii(chunk, 4, type);
  chunk.set(data, 8);
  writeCCDUint32BE(chunk, 8 + data.length, getCCDCRC32(type, data));
  return chunk;
}

function encodeCCDRawUint16Png(raw, width, height) {
  const safeWidth = Math.max(1, Math.floor(width));
  const safeHeight = Math.max(1, Math.floor(height));
  const expectedLength = safeWidth * safeHeight;
  if (!raw || raw.length < expectedLength) {
    throw new Error("Raw frame data are unavailable or incomplete.");
  }

  const scanlineLength = 1 + safeWidth * 2;
  const pngPixels = new Uint8Array(scanlineLength * safeHeight);
  let out = 0;
  for (let y = 0; y < safeHeight; y += 1) {
    pngPixels[out] = 0;
    out += 1;
    const rowOffset = y * safeWidth;
    for (let x = 0; x < safeWidth; x += 1) {
      const value = clampCCDNumber(Math.round(Number(raw[rowOffset + x]) || 0), 0, 65535);
      pngPixels[out] = (value >>> 8) & 0xff;
      pngPixels[out + 1] = value & 0xff;
      out += 2;
    }
  }

  const signature = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
  const ihdr = new Uint8Array(13);
  writeCCDUint32BE(ihdr, 0, safeWidth);
  writeCCDUint32BE(ihdr, 4, safeHeight);
  ihdr[8] = 16;
  ihdr[9] = 0;
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;
  const chunks = [
    signature,
    createCCDPNGChunk("IHDR", ihdr),
    createCCDPNGChunk("IDAT", deflateCCDStoredBlocks(pngPixels)),
    createCCDPNGChunk("IEND", new Uint8Array(0))
  ];
  const totalLength = chunks.reduce((sum, chunk) => sum + chunk.length, 0);
  const png = new Uint8Array(totalLength);
  let pos = 0;
  chunks.forEach(chunk => {
    png.set(chunk, pos);
    pos += chunk.length;
  });
  return new Blob([png], {type: "image/png"});
}

async function saveCCDRawSnapshot() {
  if (!ccdLastRaw || !ccdLastMeta) {
    setCCDMessage("Snap raw failed: no CCD raw frame is available.");
    return;
  }
  const {width, height} = getCCDFrameDimensions(ccdLastMeta);
  const filename = getCCDRawSnapshotFilename();
  try {
    const blob = encodeCCDRawUint16Png(ccdLastRaw, width, height);
    if (window.showSaveFilePicker) {
      const fileHandle = await window.showSaveFilePicker({
        suggestedName: filename,
        types: [{
          description: "16-bit raw PNG image",
          accept: {"image/png": [".png"]}
        }]
      });
      const writable = await fileHandle.createWritable();
      await writable.write(blob);
      await writable.close();
      setCCDMessage(`Saved raw snapshot: ${fileHandle.name || filename}`);
      return;
    }
    downloadCCDSnapshotBlob(blob, filename);
    setCCDMessage("Saved raw snapshot using the browser download fallback.");
  } catch (err) {
    if (err && err.name === "AbortError") {
      setCCDMessage("Raw snapshot save canceled.");
      return;
    }
    setCCDMessage(`Snap raw failed: ${err.message || err}`);
  }
}


async function saveCCDSnapshot() {
  const snapshotCanvas = cloneCCDCanvasForSnapshot();
  if (!snapshotCanvas) {
    setCCDMessage("Snap failed: CCD canvas is unavailable.");
    return;
  }
  const filename = getCCDSnapshotFilename();
  try {
    if (window.showSaveFilePicker) {
      const fileHandle = await window.showSaveFilePicker({
        suggestedName: filename,
        types: [{
          description: "PNG image",
          accept: {"image/png": [".png"]}
        }]
      });
      const blob = await canvasToPngBlob(snapshotCanvas);
      const writable = await fileHandle.createWritable();
      await writable.write(blob);
      await writable.close();
      setCCDMessage(`Saved snapshot: ${fileHandle.name || filename}`);
      return;
    }

    const blob = await canvasToPngBlob(snapshotCanvas);
    downloadCCDSnapshotBlob(blob, filename);
    setCCDMessage("Saved snapshot using the browser download fallback.");
  } catch (err) {
    if (err && err.name === "AbortError") {
      setCCDMessage("Snapshot save canceled.");
      return;
    }
    setCCDMessage(`Snap failed: ${err.message || err}`);
  }
}

