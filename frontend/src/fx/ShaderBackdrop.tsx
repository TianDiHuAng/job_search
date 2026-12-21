import { useEffect, useRef } from "react";

/**
 * Full-bleed animated WebGL backdrop: a domain-warped iridescent field with
 * grain, a slow drift and a soft mouse-follow highlight. Palette is read from
 * the active theme's CSS variables so every theme gets its own signature.
 *
 * Falls back to the CSS aurora layer when WebGL is unavailable, and renders a
 * single static frame when the user prefers reduced motion.
 */
const VERT = `#version 300 es
in vec2 a_pos;
void main() { gl_Position = vec4(a_pos, 0.0, 1.0); }
`;

const FRAG = `#version 300 es
precision highp float;
out vec4 fragColor;
uniform vec2 u_res;
uniform float u_time;
uniform vec2 u_mouse;
uniform vec3 u_c1;
uniform vec3 u_c2;
uniform vec3 u_c3;
uniform vec3 u_bg;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  float a = hash(i);
  float b = hash(i + vec2(1.0, 0.0));
  float c = hash(i + vec2(0.0, 1.0));
  float d = hash(i + vec2(1.0, 1.0));
  return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float fbm(vec2 p) {
  float v = 0.0;
  float amp = 0.55;
  for (int i = 0; i < 5; i++) {
    v += amp * noise(p);
    p = p * 2.03 + vec2(11.3, 7.7);
    amp *= 0.52;
  }
  return v;
}

void main() {
  vec2 uv = gl_FragCoord.xy / u_res.xy;
  float aspect = u_res.x / max(u_res.y, 1.0);
  vec2 p = (uv - 0.5) * vec2(aspect, 1.0);

  vec2 m = u_mouse - 0.5;
  float t = u_time * 0.045;

  vec2 q = vec2(
    fbm(p * 1.35 + vec2(t, -t * 0.8)),
    fbm(p * 1.35 + vec2(5.2 - t * 0.7, 1.3 + t))
  );
  vec2 r = vec2(
    fbm(p * 1.1 + q * 1.6 + vec2(1.7, 9.2) + m * 0.35),
    fbm(p * 1.1 + q * 1.6 + vec2(8.3, 2.8) - m * 0.25)
  );
  float f = fbm(p * 1.25 + r * 1.8);

  vec3 col = mix(u_bg, u_c1, smoothstep(0.18, 0.85, f));
  col = mix(col, u_c2, smoothstep(0.55, 1.05, f + q.x * 0.35));
  col = mix(col, u_c3, smoothstep(0.62, 1.15, f + r.y * 0.45));

  float glow = smoothstep(0.9, 0.0, length(uv - u_mouse) * 1.6);
  col += u_c2 * glow * 0.10;

  float vig = smoothstep(1.15, 0.25, length(p));
  col *= mix(0.82, 1.05, vig);

  float g = hash(gl_FragCoord.xy * 0.85 + u_time);
  col += (g - 0.5) * 0.055;

  fragColor = vec4(col, 1.0);
}
`;

function readPalette(): { c1: number[]; c2: number[]; c3: number[]; bg: number[] } {
  const styles = getComputedStyle(document.documentElement);
  const triple = (name: string, fallback: number[]) => {
    const raw = styles.getPropertyValue(name).trim();
    const parts = raw.split(/\s+/).map((n) => Number(n));
    if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return fallback;
    return parts.map((n) => n / 255);
  };
  return {
    c1: triple("--c-primary", [0.39, 0.4, 0.95]),
    c2: triple("--c-primary2", [0.13, 0.83, 0.93]),
    c3: triple("--c-accent", [0.1, 0.74, 0.61]),
    bg: triple("--c-bg", [0.03, 0.05, 0.08]),
  };
}

function compile(gl: WebGL2RenderingContext, type: number, source: string): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

export default function ShaderBackdrop({
  className = "",
  dim = 0,
}: {
  className?: string;
  dim?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const mouseRef = useRef({ x: 0.5, y: 0.5 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: false, alpha: false });
    if (!gl) return;

    const vs = compile(gl, gl.VERTEX_SHADER, VERT);
    const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
    if (!vs || !fs) return;

    const program = gl.createProgram();
    if (!program) return;
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
    gl.useProgram(program);

    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(
      gl.ARRAY_BUFFER,
      new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
      gl.STATIC_DRAW,
    );
    const loc = gl.getAttribLocation(program, "a_pos");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    const uRes = gl.getUniformLocation(program, "u_res");
    const uTime = gl.getUniformLocation(program, "u_time");
    const uMouse = gl.getUniformLocation(program, "u_mouse");
    const uC1 = gl.getUniformLocation(program, "u_c1");
    const uC2 = gl.getUniformLocation(program, "u_c2");
    const uC3 = gl.getUniformLocation(program, "u_c3");
    const uBg = gl.getUniformLocation(program, "u_bg");

    let palette = readPalette();
    let frame = 0;
    let running = true;
    let start = performance.now();
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const coarse = window.matchMedia("(pointer: coarse)").matches;
    const dprCap = coarse ? 1 : 1.5;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, dprCap);
      const width = Math.max(1, Math.floor(canvas.clientWidth * dpr));
      const height = Math.max(1, Math.floor(canvas.clientHeight * dpr));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
        gl.viewport(0, 0, width, height);
      }
    };

    const draw = (now: number) => {
      resize();
      gl.uniform2f(uRes, canvas.width, canvas.height);
      gl.uniform1f(uTime, (now - start) / 1000);
      gl.uniform2f(uMouse, mouseRef.current.x, mouseRef.current.y);
      gl.uniform3fv(uC1, palette.c1);
      gl.uniform3fv(uC2, palette.c2);
      gl.uniform3fv(uC3, palette.c3);
      gl.uniform3fv(uBg, palette.bg);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    };

    const loop = (now: number) => {
      if (!running) return;
      draw(now);
      frame = requestAnimationFrame(loop);
    };

    const onMove = (event: PointerEvent) => {
      mouseRef.current = {
        x: event.clientX / Math.max(window.innerWidth, 1),
        y: 1 - event.clientY / Math.max(window.innerHeight, 1),
      };
    };
    const onVisibility = () => {
      running = !document.hidden && !reduce && !coarse;
      if (running) {
        start = performance.now();
        frame = requestAnimationFrame(loop);
      } else {
        cancelAnimationFrame(frame);
        draw(performance.now());
      }
    };
    const onTheme = () => {
      palette = readPalette();
      draw(performance.now());
    };

    const observer = new MutationObserver(onTheme);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    window.addEventListener("pointermove", onMove, { passive: true });
    document.addEventListener("visibilitychange", onVisibility);

    if (reduce || coarse) {
      draw(performance.now());
    } else {
      frame = requestAnimationFrame(loop);
    }

    return () => {
      running = false;
      cancelAnimationFrame(frame);
      window.removeEventListener("pointermove", onMove);
      document.removeEventListener("visibilitychange", onVisibility);
      observer.disconnect();
      gl.deleteProgram(program);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
      gl.deleteBuffer(buffer);
    };
  }, []);

  return (
    <div className={`pointer-events-none absolute inset-0 -z-10 overflow-hidden ${className}`} aria-hidden>
      <canvas ref={canvasRef} className="h-full w-full" />
      {dim > 0 ? <div className="absolute inset-0" style={{ background: `rgba(0,0,0,${dim})` }} /> : null}
    </div>
  );
}
