/** Colours that pour over each other like paint, drawn by the graphics card. */
export interface Pour {
  /** `null` is a hole: what lies behind the picture shows through. */
  color: string | null;
  /** When it starts and how long it takes to cover everything, in milliseconds. */
  at: number;
  length: number;
  /** The way it runs, in degrees; `null` wells up in the middle. And how much it turns around the middle. */
  way: number | null;
  turn: number;
  /** How far it gets: 1 covers everything, and out of the middle about 3.4 does. */
  to?: number;
}
const MOST = 6;

const FRAME = `
precision highp float;
uniform vec2 size; uniform float time; uniform vec4 base;
uniform vec4 color[${String(MOST)}]; uniform vec4 run[${String(MOST)}];
void main() {
  // The same amount of liquid on a phone as on a wide screen.
  vec2 half_ = size / sqrt(size.x * size.y) * .5;
  vec2 p = (gl_FragCoord.xy / size - .5) * 2. * half_;
  float px = 2. / sqrt(size.x * size.y);
  vec4 seen = base;
  for (int i = 0; i < ${String(MOST)}; i++) {
    float went = run[i].x;
    if (went <= 0.) continue;
    float seed = float(i) * 2.4 + 1.;
    // Turned around the middle, most where it is nearest.
    float a = run[i].w * (1. - min(went, 1.)) * exp(-dot(p, p) * 2.2);
    vec2 q = mat2(cos(a), -sin(a), sin(a), cos(a)) * p;
    // Folded into itself a few times, which is what makes it run like paint.
    float f = 1.7;
    for (int k = 0; k < 4; k++) {
      q += .30 / f * sin(q.yx * f * 1.9 + vec2(seed, seed * 1.7) + time * vec2(.9, -.7) + float(k) * 1.3);
      f *= 1.55;
    }
    vec2 way = run[i].yz;
    float along = dot(q, way), across = dot(q, vec2(-way.y, way.x));
    float reach = dot(half_, abs(way));
    // Long tongues that run ahead, and small ones on them.
    float tongue = .30 * sin(across * 5.2 + seed * 3.1 + along * 1.1) + .13 * sin(across * 11.7 - seed + along * 2.3) + .05 * sin(across * 23. + seed * 5. + along * 6.);
    float room = reach + .78;
    float edge = mix(-room, room, went) - along + tongue;
    float soft = 7.;
    if (dot(way, way) < .5) {
      // Out of the middle: as wide as the logo, with a loose rim.
      vec2 c = mix(p, q, .2) / vec2(min(half_.x * 1.18, .54), .3);
      float turned = atan(c.y, c.x);
      float loose = .11 * sin(turned * 3. + time * 1.5 + seed) + .06 * sin(turned * 5. - time * 2.1) + .03 * sin(turned * 9. + time * 1.1 + seed);
      edge = (went - length(c) + loose * min(went * 2., 1.)) * .3;
      soft = 22.;
    }
    float cover = smoothstep(-px * 1.4, px * 1.4, edge);
    // The rim takes some of the colour it runs into.
    vec4 body = color[i];
    float rim = exp(-max(edge, 0.) * soft);
    body.rgb = mix(body.rgb, mix(body.rgb, seen.rgb, .55) + .05, rim * body.a * seen.a);
    seen = mix(seen, body, cover);
  }
  gl_FragColor = seen;
}`;

const rgba = (hex: string | null): number[] => (hex ? [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).concat(1) : [0, 0, 0, 0]);
/** Slow, fast, slow. */
const ease = (x: number) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));

export interface Liquid {
  /** Draws one moment, `ms` after the first pour; `flow` is how long the paint has been moving, if it slowed down. */
  draw: (base: string | null, pours: readonly Pour[], ms: number, flow?: number) => void;
  destroy: () => void;
}
/** `null` where there is no graphics card to draw it. */
export function liquid(canvas: HTMLCanvasElement): Liquid | null {
  const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false });
  const program = gl?.createProgram();
  if (!gl || !program) return null;
  for (const [type, source] of [[gl.VERTEX_SHADER, "attribute vec2 at; void main() { gl_Position = vec4(at, 0., 1.); }"], [gl.FRAGMENT_SHADER, FRAME]] as const) {
    const shader = gl.createShader(type);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  gl.enableVertexAttribArray(0);
  gl.bindAttribLocation(program, 0, "at");
  gl.vertexAttribPointer(gl.getAttribLocation(program, "at"), 2, gl.FLOAT, false, 0, 0);
  const place = (name: string) => gl.getUniformLocation(program, name);
  const [size, time, base, color, run] = ["size", "time", "base", "color", "run"].map(place);
  return {
    draw: (from, pours, ms, flow = ms) => {
      // Sharp enough, and light enough for a simple phone.
      const [w, h] = [canvas.clientWidth, canvas.clientHeight];
      const scale = Math.min(window.devicePixelRatio || 1, Math.sqrt(1.6e6 / Math.max(1, w * h)));
      const [cw, ch] = [Math.max(1, Math.round(w * scale)), Math.max(1, Math.round(h * scale))];
      if (canvas.width !== cw || canvas.height !== ch) [canvas.width, canvas.height] = [cw, ch];
      gl.viewport(0, 0, cw, ch);
      const all = Array.from({ length: MOST }, (_, i) => pours[i]);
      gl.uniform2f(size ?? null, cw, ch);
      gl.uniform1f(time ?? null, flow / 1000);
      gl.uniform4fv(base ?? null, rgba(from));
      gl.uniform4fv(color ?? null, all.flatMap((p) => rgba(p?.color ?? null)));
      gl.uniform4fv(run ?? null, all.flatMap((p) => (p ? [ease((ms - p.at) / p.length) * (p.to ?? 1), p.way === null ? 0 : Math.cos((p.way * Math.PI) / 180), p.way === null ? 0 : Math.sin((p.way * Math.PI) / 180), p.turn] : [0, 1, 0, 0])));
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    },
    destroy: () => { gl.getExtension("WEBGL_lose_context")?.loseContext(); },
  };
}
