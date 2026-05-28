function createCCDWebGLShader(gl, type, source) {
  const shader = gl.createShader(type);
  if (!shader) throw new Error("Unable to create WebGL shader.");
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const info = gl.getShaderInfoLog(shader) || "unknown shader compile error";
    gl.deleteShader(shader);
    throw new Error(info);
  }
  return shader;
}

function createCCDWebGLProgram(gl, vertexSource, fragmentSource) {
  const vertexShader = createCCDWebGLShader(gl, gl.VERTEX_SHADER, vertexSource);
  const fragmentShader = createCCDWebGLShader(gl, gl.FRAGMENT_SHADER, fragmentSource);
  const program = gl.createProgram();
  if (!program) throw new Error("Unable to create WebGL program.");
  gl.attachShader(program, vertexShader);
  gl.attachShader(program, fragmentShader);
  gl.linkProgram(program);
  gl.deleteShader(vertexShader);
  gl.deleteShader(fragmentShader);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    const info = gl.getProgramInfoLog(program) || "unknown program link error";
    gl.deleteProgram(program);
    throw new Error(info);
  }
  return program;
}

function createCCDWebGLTextureRenderer(canvas) {
  if (!canvas || !window.WebGLRenderingContext) return null;
  const gl = canvas.getContext("webgl", {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
    preserveDrawingBuffer: false,
    powerPreference: "high-performance"
  }) || canvas.getContext("experimental-webgl", {
    alpha: false,
    antialias: false,
    depth: false,
    stencil: false,
    preserveDrawingBuffer: false
  });
  if (!gl) return null;

  const vertexSource = `
    attribute vec2 a_position;
    attribute vec2 a_texCoord;
    uniform vec2 u_zoomOrigin;
    uniform vec2 u_zoomSize;
    uniform float u_rotate90Cw;
    varying vec2 v_texCoord;
    void main() {
      gl_Position = vec4(a_position, 0.0, 1.0);
      vec2 displayCoord = vec2(a_texCoord.x, 1.0 - a_texCoord.y);
      if (u_rotate90Cw > 0.5) {
        // First use the lower-left coordinate system, then rotate that
        // lower-left-oriented image 90° clockwise.
        displayCoord = vec2(a_texCoord.y, a_texCoord.x);
      }
      v_texCoord = u_zoomOrigin + displayCoord * u_zoomSize;
    }
  `;

  const buildFragmentSource = (gridX, gridY) => `
    precision highp float;
    const int GRID_X = ${gridX};
    const int GRID_Y = ${gridY};
    uniform sampler2D u_raw;
    uniform sampler2D u_colormap;
    uniform vec2 u_rawSize;
    uniform vec2 u_binSizeSource;
    uniform float u_areaBinEnabled;
    uniform float u_minValue;
    uniform float u_invRange;
    varying vec2 v_texCoord;

    float decodeRawTexel(vec4 rawTexel) {
      return rawTexel.r * 255.0 + rawTexel.a * 65280.0;
    }

    float readRawValue(vec2 uv) {
      vec2 halfTexel = 0.5 / u_rawSize;
      vec2 safeUv = clamp(uv, halfTexel, vec2(1.0) - halfTexel);
      return decodeRawTexel(texture2D(u_raw, safeUv));
    }

    float readRawPixel(float px, float py) {
      vec2 uv = (vec2(px, py) + vec2(0.5)) / u_rawSize;
      return decodeRawTexel(texture2D(u_raw, uv));
    }

    float readAreaWeightedRawValue(vec2 centerUv) {
      vec2 centerSource = centerUv * u_rawSize;
      vec2 halfBin = 0.5 * u_binSizeSource;
      vec2 areaMin = max(centerSource - halfBin, vec2(0.0));
      vec2 areaMax = min(centerSource + halfBin, u_rawSize);
      vec2 basePixel = floor(areaMin);
      float weightedSum = 0.0;
      float areaSum = 0.0;

      for (int iy = 0; iy < GRID_Y; iy++) {
        float py = basePixel.y + float(iy);
        float overlapY = max(0.0, min(py + 1.0, areaMax.y) - max(py, areaMin.y));
        if (overlapY > 0.0) {
          for (int ix = 0; ix < GRID_X; ix++) {
            float px = basePixel.x + float(ix);
            float overlapX = max(0.0, min(px + 1.0, areaMax.x) - max(px, areaMin.x));
            float weight = overlapX * overlapY;
            if (weight > 0.0) {
              weightedSum += readRawPixel(px, py) * weight;
              areaSum += weight;
            }
          }
        }
      }
      return (areaSum > 0.0) ? (weightedSum / areaSum) : readRawValue(centerUv);
    }

    void main() {
      // Average/bin the linear raw ADU values first.  The colormap LUT is
      // applied only after the raw area-weighted average has been computed.
      float rawValue = (u_areaBinEnabled > 0.5)
        ? readAreaWeightedRawValue(v_texCoord)
        : readRawValue(v_texCoord);
      float normalized = clamp((rawValue - u_minValue) * u_invRange, 0.0, 1.0);
      float lutIndex = floor(normalized * 1023.0 + 0.5);
      float lutX = (lutIndex + 0.5) / 1024.0;
      gl_FragColor = texture2D(u_colormap, vec2(lutX, 0.5));
    }
  `;

  const vertexBuffer = gl.createBuffer();
  const rawTexture = gl.createTexture();
  const colormapTexture = gl.createTexture();
  if (!vertexBuffer || !rawTexture || !colormapTexture) {
    throw new Error("Unable to allocate WebGL buffers/textures.");
  }

  const vertices = new Float32Array([
    -1, -1, 0, 1,
     1, -1, 1, 1,
    -1,  1, 0, 0,
     1,  1, 1, 0
  ]);

  gl.bindBuffer(gl.ARRAY_BUFFER, vertexBuffer);
  gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);

  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, rawTexture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

  gl.activeTexture(gl.TEXTURE1);
  gl.bindTexture(gl.TEXTURE_2D, colormapTexture);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);

  gl.disable(gl.DEPTH_TEST);
  gl.disable(gl.BLEND);
  gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);

  const programCache = new Map();
  const getProgramBundle = (gridX, gridY) => {
    const safeGridX = clampCCDNumber(Math.floor(gridX) || 1, 1, CCD_AREA_BIN_MAX_GRID);
    const safeGridY = clampCCDNumber(Math.floor(gridY) || 1, 1, CCD_AREA_BIN_MAX_GRID);
    const key = `${safeGridX}x${safeGridY}`;
    if (programCache.has(key)) return programCache.get(key);

    const program = createCCDWebGLProgram(gl, vertexSource, buildFragmentSource(safeGridX, safeGridY));
    const bundle = {
      program,
      gridX: safeGridX,
      gridY: safeGridY,
      positionLocation: gl.getAttribLocation(program, "a_position"),
      texCoordLocation: gl.getAttribLocation(program, "a_texCoord"),
      zoomOriginLocation: gl.getUniformLocation(program, "u_zoomOrigin"),
      zoomSizeLocation: gl.getUniformLocation(program, "u_zoomSize"),
      rotate90CwLocation: gl.getUniformLocation(program, "u_rotate90Cw"),
      rawSizeLocation: gl.getUniformLocation(program, "u_rawSize"),
      binSizeSourceLocation: gl.getUniformLocation(program, "u_binSizeSource"),
      areaBinEnabledLocation: gl.getUniformLocation(program, "u_areaBinEnabled"),
      minValueLocation: gl.getUniformLocation(program, "u_minValue"),
      invRangeLocation: gl.getUniformLocation(program, "u_invRange"),
      rawSamplerLocation: gl.getUniformLocation(program, "u_raw"),
      colormapSamplerLocation: gl.getUniformLocation(program, "u_colormap")
    };

    gl.useProgram(program);
    gl.uniform1i(bundle.rawSamplerLocation, 0);
    gl.uniform1i(bundle.colormapSamplerLocation, 1);
    programCache.set(key, bundle);
    return bundle;
  };

  // Compile the common no-bin program up front so WebGL availability is checked
  // during initialization instead of on the first live frame.
  getProgramBundle(1, 1);

  return {
    gl,
    canvas,
    maxTextureSize: gl.getParameter(gl.MAX_TEXTURE_SIZE) || 0,
    rawWidth: 0,
    rawHeight: 0,
    colormapName: "",
    render(raw, width, height, visibleWindow, range, colormapName, colormapLut, rotate90Cw = false) {
      if (!raw || raw.length < width * height) throw new Error("Raw frame data are incomplete.");
      if (width > this.maxTextureSize || height > this.maxTextureSize) {
        throw new Error(`Frame ${width} × ${height} exceeds WebGL max texture size ${this.maxTextureSize}.`);
      }
      const byteLength = width * height * 2;
      if (raw.byteLength < byteLength) throw new Error("Raw frame byte length is incomplete.");
      const rawBytes = new Uint8Array(raw.buffer, raw.byteOffset, byteLength);

      const visibleWidth = Math.max(1, visibleWindow.x1 - visibleWindow.x0);
      const visibleHeight = Math.max(1, visibleWindow.y1 - visibleWindow.y0);
      const outputWidth = Math.max(1, canvas.width);
      const outputHeight = Math.max(1, canvas.height);
      const footprintOutput = getCCDAreaBinFootprintOutputDimensions(canvas);
      const footprintOutputWidth = Math.max(1, footprintOutput.width);
      const footprintOutputHeight = Math.max(1, footprintOutput.height);
      const binSourceWidth = rotate90Cw ? (visibleWidth / footprintOutputHeight) : (visibleWidth / footprintOutputWidth);
      const binSourceHeight = rotate90Cw ? (visibleHeight / footprintOutputWidth) : (visibleHeight / footprintOutputHeight);
      const useAreaBin = CCD_WEBGL_AREA_BIN_ENABLED && (binSourceWidth > 1.0001 || binSourceHeight > 1.0001);
      const binGrid = useAreaBin ? getCCDExactAreaBinGrid(binSourceWidth, binSourceHeight) : {x: 1, y: 1, exact: true};
      if (useAreaBin && !binGrid.exact) {
        // The Canvas 2D fallback below has an uncapped exact implementation.
        // Returning false lets the caller use that path without destroying the
        // WebGL renderer for normal-size views.
        return false;
      }
      const bundle = getProgramBundle(binGrid.x, binGrid.y);

      gl.useProgram(bundle.program);
      gl.bindBuffer(gl.ARRAY_BUFFER, vertexBuffer);
      gl.enableVertexAttribArray(bundle.positionLocation);
      gl.vertexAttribPointer(bundle.positionLocation, 2, gl.FLOAT, false, 16, 0);
      gl.enableVertexAttribArray(bundle.texCoordLocation);
      gl.vertexAttribPointer(bundle.texCoordLocation, 2, gl.FLOAT, false, 16, 8);
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, rawTexture);
      if (this.rawWidth !== width || this.rawHeight !== height) {
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.LUMINANCE_ALPHA, width, height, 0, gl.LUMINANCE_ALPHA, gl.UNSIGNED_BYTE, rawBytes);
        this.rawWidth = width;
        this.rawHeight = height;
      } else {
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, width, height, gl.LUMINANCE_ALPHA, gl.UNSIGNED_BYTE, rawBytes);
      }

      if (this.colormapName !== colormapName) {
        gl.activeTexture(gl.TEXTURE1);
        gl.bindTexture(gl.TEXTURE_2D, colormapTexture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, LUT_SIZE, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, colormapLut);
        this.colormapName = colormapName;
      }

      gl.uniform2f(bundle.zoomOriginLocation, visibleWindow.x0 / width, visibleWindow.y0 / height);
      gl.uniform2f(bundle.zoomSizeLocation, visibleWidth / width, visibleHeight / height);
      gl.uniform1f(bundle.rotate90CwLocation, rotate90Cw ? 1.0 : 0.0);
      gl.uniform2f(bundle.rawSizeLocation, width, height);
      gl.uniform2f(bundle.binSizeSourceLocation, binSourceWidth, binSourceHeight);
      gl.uniform1f(bundle.areaBinEnabledLocation, useAreaBin ? 1.0 : 0.0);
      gl.uniform1f(bundle.minValueLocation, range.minValue);
      gl.uniform1f(bundle.invRangeLocation, 1.0 / Math.max(1, range.maxValue - range.minValue));

      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
      if (window.VIGAS_DEBUG_WEBGL) {
        const error = gl.getError();
        if (error !== gl.NO_ERROR) throw new Error(`WebGL render error ${error}.`);
      }
    },
    clear() {
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.clearColor(0.008, 0.024, 0.09, 1.0);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }
  };
}

