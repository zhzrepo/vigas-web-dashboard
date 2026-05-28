function clampByte(value) {
  if (value < 0) return 0;
  if (value > 255) return 255;
  return value | 0;
}

const CCD_COLORMAP_TABLES = {
  viridis: [
    [68, 1, 84], [71, 44, 122], [59, 81, 139], [44, 113, 142], [33, 144, 141],
    [39, 173, 129], [92, 200, 99], [170, 220, 50], [253, 231, 37]
  ],
  cividis: [
    [0, 34, 78], [26, 56, 111], [67, 78, 108], [97, 101, 111], [125, 124, 120],
    [155, 148, 118], [188, 174, 108], [222, 201, 88], [254, 232, 56]
  ],
  plasma: [
    [13, 8, 135], [75, 3, 161], [125, 3, 168], [168, 34, 150], [203, 70, 121],
    [229, 107, 93], [248, 148, 65], [253, 195, 40], [240, 249, 33]
  ],
  inferno: [
    [0, 0, 4], [31, 12, 72], [85, 15, 109], [136, 34, 106], [186, 54, 85],
    [227, 89, 51], [249, 140, 10], [249, 201, 50], [252, 255, 164]
  ],
  magma: [
    [0, 0, 4], [28, 16, 68], [79, 18, 123], [129, 37, 129], [181, 54, 122],
    [229, 80, 100], [251, 135, 97], [254, 194, 135], [252, 253, 191]
  ],
  turbo: [
    [48, 18, 59], [50, 92, 207], [26, 166, 221], [59, 221, 120], [182, 229, 43],
    [251, 185, 56], [238, 96, 42], [178, 34, 34], [122, 4, 3]
  ],
  "andor-false1": [
    [0, 0, 0], [0, 0, 92], [0, 74, 255], [0, 210, 255], [0, 255, 96],
    [255, 255, 0], [255, 128, 0], [255, 0, 0], [255, 255, 255]
  ],
  "andor-false2": [
    [0, 0, 0], [55, 0, 85], [120, 0, 180], [20, 55, 255], [0, 190, 210],
    [0, 210, 80], [255, 230, 0], [255, 80, 0], [255, 255, 255]
  ]
};

function sampleCCDColorTable(value, table) {
  const x = Math.max(0, Math.min(LUT_MAX_INDEX, value)) / LUT_MAX_INDEX;
  const scaled = x * (table.length - 1);
  const i0 = Math.floor(scaled);
  const i1 = Math.min(table.length - 1, i0 + 1);
  const f = scaled - i0;
  const c0 = table[i0];
  const c1 = table[i1];
  return [
    clampByte(c0[0] + (c1[0] - c0[0]) * f),
    clampByte(c0[1] + (c1[1] - c0[1]) * f),
    clampByte(c0[2] + (c1[2] - c0[2]) * f)
  ];
}

function sampleCCDJet(value) {
  const x = Math.max(0, Math.min(LUT_MAX_INDEX, value)) / LUT_MAX_INDEX;
  const r = clampByte(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 3))));
  const g = clampByte(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 2))));
  const b = clampByte(255 * Math.max(0, Math.min(1, 1.5 - Math.abs(4 * x - 1))));
  return [r, g, b];
}

function buildCCDColormapLUT(colormap) {
  const lut = new Uint8ClampedArray(LUT_SIZE * 4);
  const table = CCD_COLORMAP_TABLES[colormap];
  for (let value = 0; value < LUT_SIZE; value += 1) {
    let rgb;
    if (colormap === "jet") rgb = sampleCCDJet(value);
    else if (table) rgb = sampleCCDColorTable(value, table);
    else {
      const gray = clampByte((value / LUT_MAX_INDEX) * 255);
      rgb = [gray, gray, gray];
    }
    const idx = value * 4;
    lut[idx] = rgb[0];
    lut[idx + 1] = rgb[1];
    lut[idx + 2] = rgb[2];
    lut[idx + 3] = 255;
  }
  return lut;
}

function getCCDColormapLUT(colormap) {
  const name = CCD_ALLOWED_COLORMAPS.has(colormap) ? colormap : "gray";
  if (!ccdColormapLutCache[name]) {
    ccdColormapLutCache[name] = buildCCDColormapLUT(name);
  }
  return ccdColormapLutCache[name];
}

function prebuildCCDColormapLUTs() {
  CCD_ALLOWED_COLORMAPS.forEach(name => getCCDColormapLUT(name));
}

