// The only file that loads three.js. `index.tsx` imports it when a scene is shown.
import * as THREE from 'three';
import { EDGE } from './mesh';
import { prepare, toWorld, type SceneObject, type Selection } from './scene';
import { light, rgb, type DrawingStyle } from './style';
import type { DepthMap } from './svg';
import { dot } from './vector';
import { basis, type View } from './view';

const SURFACE_VERTEX = /* glsl */ `
attribute vec2 tag; varying vec3 vNormal; varying vec2 vTag; varying float vToward; uniform vec3 toward;
void main() { vNormal = normalize(mat3(viewMatrix) * mat3(modelMatrix) * normal); vTag = tag; vec4 w = modelMatrix * vec4(position, 1.0); vToward = dot(w.xyz, toward); gl_Position = projectionMatrix * viewMatrix * w; }`;
const SURFACE_FRAGMENT = /* glsl */ `
varying vec3 vNormal; varying vec2 vTag; uniform vec3 tones[TONES]; uniform float chosen[TONES]; uniform vec3 section, selected; uniform float shading, highlight;
void main() {
  int part = int(vTag.x + 0.5); vec3 base = vec3(1.0);
  for (int i = 0; i < TONES; i++) if (i == part) base = mix(tones[i], selected, chosen[i]);
  if (vTag.y > 0.5) base = section;
  vec3 n = normalize(vNormal), l = normalize(vec3(-0.45, 0.8, 0.65)); float d = max(dot(n, l), 0.0) * 0.75 + 0.25 * (0.5 + 0.5 * n.y);
  float s = pow(max(dot(n, normalize(l + vec3(0.0, 0.0, 1.0))), 0.0), 28.0);
  gl_FragColor = vec4(base * mix(1.0, 0.34 + 0.74 * d, shading) + highlight * s, 1.0);
}`;
const CODE_FRAGMENT = /* glsl */ `
varying vec2 vTag; varying float vToward; uniform float first; uniform bool depthOnly; uniform vec2 range;
vec3 pack(float v) { vec3 p = fract(v * vec3(1.0, 255.0, 65025.0)); return p - vec3(p.yz / 255.0, 0.0); }
void main() {
  if (depthOnly) { gl_FragColor = vec4(pack(clamp((vToward - range.x) / (range.y - range.x), 0.0, 0.9999)), 1.0); return; }
  float id = first + floor(vTag.x + 0.5) + 1.0; gl_FragColor = vec4(mod(id, 256.0) / 255.0, floor(mod(id / 256.0, 256.0)) / 255.0, floor(id / 65536.0) / 255.0, 1.0);
}`;
/* Each line is a rectangle on the screen. It is kept or dropped from the normals at its two sides, and its fragments are
   compared at the middle of the line with the depth of the surfaces, so that its whole width appears or none of it. */
const LINE_VERTEX = /* glsl */ `
attribute vec3 lineStart, lineEnd, normal1, normal2; attribute vec3 kindSize; attribute float linePart;
uniform vec3 toward, widths; uniform vec2 paper; uniform float pixels, scale; uniform vec2 slack; uniform float chosen[TONES];
flat varying vec4 vEnds; flat varying vec3 vDepthHalf; flat varying vec3 vShow;
void main() {
  mat3 turn = mat3(modelMatrix); bool a = dot(turn * normal1, toward) > 1e-4, b = dot(turn * normal2, toward) > 1e-4; float width = 0.0;
  if (kindSize.x > 1.5) width = a || dot(normal1, normal1) < 0.5 ? widths.x : 0.0; else if (a != b) width = widths.z; else if (kindSize.x > 0.5 && a) width = widths.y;
  float strength = kindSize.y > 0.0 ? smoothstep(4.0, 9.0, kindSize.y * scale) : 1.0;
  if (width == 0.0 || strength == 0.0) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
  mat4 m = projectionMatrix * viewMatrix * modelMatrix; vec4 p = m * vec4(lineStart, 1.0), q = m * vec4(lineEnd, 1.0);
  vec2 s = (p.xy * 0.5 + 0.5) * paper, e = (q.xy * 0.5 + 0.5) * paper, d = e - s; float l = length(d); d = l > 1e-4 ? d / l : vec2(1.0, 0.0);
  float half_ = width * pixels * 0.5, reach = half_ + 1.0; vec2 at = mix(s, e, position.x) + d * reach * (position.x * 2.0 - 1.0) + vec2(-d.y, d.x) * reach * position.y;
  vEnds = vec4(s, e); vDepthHalf = vec3(p.z, q.z, half_); vShow = vec3(strength, 0.0, min(slack.x, kindSize.z * slack.y));
  for (int i = 0; i < TONES; i++) if (i == int(linePart + 0.5)) vShow.y = chosen[i];
  gl_Position = vec4(at / paper * 2.0 - 1.0, 0.0, 1.0);
}`;
const LINE_FRAGMENT = /* glsl */ `
uniform highp sampler2D depths; uniform vec2 paper; uniform vec3 ink, selected; uniform vec3 blank; uniform float pixels, limit;
flat varying vec4 vEnds; flat varying vec3 vDepthHalf; flat varying vec3 vShow;
float nearest(vec2 p) { return texture2D(depths, p / paper).x; }
void main() {
  vec2 d = vEnds.zw - vEnds.xy; float l = max(dot(d, d), 1e-8), t = clamp(dot(gl_FragCoord.xy - vEnds.xy, d) / l, 0.0, 1.0); vec2 c = vEnds.xy + d * t, n = vec2(-d.y, d.x) / sqrt(l) * (vShow.z < limit * 0.99 ? 0.375 : 0.75) * max(1.0, pixels * 0.75);
  float z = mix(vDepthHalf.x, vDepthHalf.y, t) * 0.5 + 0.5 - vShow.z;
  if (z > nearest(c) && z > nearest(c + n) && z > nearest(c - n)) discard;
  float cover = clamp(vDepthHalf.z + 0.5 - length(gl_FragCoord.xy - c), 0.0, 1.0) * min(1.0, vDepthHalf.z * 2.0) * vShow.x; if (cover <= 0.0) discard;
  gl_FragColor = vec4(mix(blank, mix(ink, selected, vShow.y), cover), 1.0);
}`;

type Shown = { object: SceneObject; first: number; meshes: THREE.Mesh[]; uniforms: Record<string, THREE.IUniform>; tones: string[] };
export type Renderer = ReturnType<typeof createRenderer>;

/** Throws when the browser gives no WebGL. */
export function createRenderer(canvas: HTMLCanvasElement) {
  const gl = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  gl.autoClear = false;
  const shared = {
    toward: { value: new THREE.Vector3() }, section: { value: new THREE.Color() }, selected: { value: new THREE.Color() }, shading: { value: 0 }, highlight: { value: 0 }, depthOnly: { value: false }, range: { value: new THREE.Vector2() },
    widths: { value: new THREE.Vector3() }, paper: { value: new THREE.Vector2(1, 1) }, pixels: { value: 1 }, scale: { value: 1 }, depths: { value: null as THREE.Texture | null }, ink: { value: new THREE.Color() }, chosenInk: { value: new THREE.Color() }, slack: { value: new THREE.Vector2() }, blank: { value: new THREE.Color() }, limit: { value: 0 }, background: { value: new THREE.Color() },
  };
  const surfaces = new THREE.Scene(), codes = new THREE.Scene(), lines = new THREE.Scene(), sheet = new THREE.Scene(), camera = new THREE.OrthographicCamera();
  camera.matrixAutoUpdate = false; camera.matrixWorldAutoUpdate = false;
  const target = new THREE.WebGLRenderTarget(1, 1, { minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthTexture: new THREE.DepthTexture(1, 1, THREE.UnsignedIntType) });
  shared.depths.value = target.depthTexture;
  const base = new THREE.InstancedBufferGeometry(); base.setAttribute('position', new THREE.Float32BufferAttribute([0, -1, 0, 1, -1, 0, 1, 1, 0, 0, 1, 0], 3)); base.setIndex([0, 1, 2, 0, 2, 3]);
  const paper = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ uniforms: { background: shared.background }, vertexShader: 'void main() { gl_Position = vec4(position.xy, 1.0, 1.0); }', fragmentShader: 'uniform vec3 background; void main() { gl_FragColor = vec4(background, 1.0); }', depthTest: false, depthWrite: false }));
  paper.frustumCulled = false; sheet.add(paper);
  let fineness = 1, shown: Shown[] = [], center = new THREE.Vector3(), radius = 1, blendsLight = true;
  // Colours go to the screen as they are written in the style, without conversion.
  const paint = (c: THREE.Color, hex: string) => { [c.r, c.g, c.b] = rgb(hex); };

  function drop(s: Shown) { for (const m of s.meshes) { m.removeFromParent(); m.geometry.dispose(); (m.material as THREE.Material).dispose(); } }
  function setObjects(objects: readonly SceneObject[]) {
    let first = 0; const old = new Map(shown.map((s) => [s.object.id, s])), box = new THREE.Box3();
    shown = objects.map((object) => {
      const before = old.get(object.id), parts = Math.max(1, object.parts.length); let now: Shown;
      if (before && before.object.parts === object.parts) { old.delete(object.id); now = { ...before, object, first }; }
      else {
        const data = prepare(object.parts), uniforms = { tones: { value: Array.from({ length: parts }, () => new THREE.Color()) }, chosen: { value: new Array(parts).fill(0) }, first: { value: first } }, defines = { TONES: parts };
        const surface = new THREE.BufferGeometry(); surface.setAttribute('position', new THREE.BufferAttribute(data.corners, 3)); surface.setAttribute('normal', new THREE.BufferAttribute(data.normals, 3)); surface.setAttribute('tag', new THREE.BufferAttribute(data.tags, 2));
        const line = new THREE.InstancedBufferGeometry(); line.setAttribute('position', base.getAttribute('position')); line.setIndex(base.getIndex());
        const buffer = new THREE.InstancedInterleavedBuffer(data.edges, EDGE); (['lineStart', 'lineEnd', 'normal1', 'normal2'] as const).forEach((name, i) => line.setAttribute(name, new THREE.InterleavedBufferAttribute(buffer, 3, i * 3)));
        line.setAttribute('kindSize', new THREE.InterleavedBufferAttribute(buffer, 3, 12)); line.setAttribute('linePart', new THREE.InstancedBufferAttribute(data.edgeParts, 1)); line.instanceCount = data.edgeParts.length;
        // Pushed back one step, so that a part that lies on another does not flicker.
        const face = new THREE.ShaderMaterial({ defines, uniforms: { ...uniforms, toward: shared.toward, section: shared.section, selected: shared.selected, shading: shared.shading, highlight: shared.highlight }, vertexShader: SURFACE_VERTEX, fragmentShader: SURFACE_FRAGMENT });
        const code = new THREE.ShaderMaterial({ uniforms: { first: uniforms.first, toward: shared.toward, depthOnly: shared.depthOnly, range: shared.range }, vertexShader: SURFACE_VERTEX, fragmentShader: CODE_FRAGMENT, blending: THREE.NoBlending });
        const edge = new THREE.ShaderMaterial({ defines, uniforms: { chosen: uniforms.chosen, toward: shared.toward, widths: shared.widths, paper: shared.paper, pixels: shared.pixels, scale: shared.scale, depths: shared.depths, ink: shared.ink, selected: shared.chosenInk, slack: shared.slack, blank: shared.blank, limit: shared.limit }, vertexShader: LINE_VERTEX, fragmentShader: LINE_FRAGMENT, depthTest: false, depthWrite: false, transparent: true, side: THREE.DoubleSide, blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendEquation: blendsLight ? THREE.MinEquation : THREE.MaxEquation });
        now = { object, first, uniforms, tones: object.parts.map((p) => p.tone ?? 'default'), meshes: [new THREE.Mesh(surface, face), new THREE.Mesh(surface, code), new THREE.Mesh(line, edge)] };
        now.meshes.forEach((m, i) => { m.frustumCulled = false; m.matrixAutoUpdate = false; [surfaces, codes, lines][i].add(m); });
      }
      now.uniforms.first.value = first; first += parts;
      const [x, y, z] = object.position ?? [0, 0, 0];
      for (const m of now.meshes) { m.matrix.makeRotationY((-(object.turn ?? 0) * Math.PI) / 180).setPosition(x, y, z); m.matrixWorldNeedsUpdate = true; }
      const { corners } = prepare(object.parts); for (let i = 0; i < corners.length; i += 9) box.expandByPoint(new THREE.Vector3(...toWorld(object, [corners[i], corners[i + 1], corners[i + 2]])));
      return now;
    });
    old.forEach(drop);
    if (!box.isEmpty()) { center = box.getCenter(new THREE.Vector3()); radius = box.getSize(new THREE.Vector3()).length() * 0.52 + 0.01; }
  }
  function aim(view: View) {
    const { right, up, toward } = basis(view), w = view.width / 2 / view.scale, h = view.height / 2 / view.scale, middle = dot([center.x - view.target[0], center.y - view.target[1], center.z - view.target[2]], toward);
    camera.matrixWorld.set(right[0], up[0], toward[0], view.target[0], right[1], up[1], toward[1], view.target[1], right[2], up[2], toward[2], view.target[2], 0, 0, 0, 1); camera.matrixWorldInverse.copy(camera.matrixWorld).invert();
    camera.left = -w; camera.right = w; camera.top = h; camera.bottom = -h; camera.near = -(middle + radius); camera.far = -(middle - radius); camera.updateProjectionMatrix();
    shared.toward.value.set(...(toward as [number, number, number])); shared.scale.value = view.scale; shared.limit.value = 2 / view.scale / radius; shared.slack.value.set(2 / view.scale / radius, 0.5 / radius);
    return dot([center.x, center.y, center.z], toward);
  }
  const pass = (scene: THREE.Scene, to: THREE.WebGLRenderTarget | null, clear: boolean) => { gl.setRenderTarget(to); if (clear) { gl.setClearColor(0x000000, 0); gl.clear(); } gl.render(scene, camera); };
  // The depths are finer than the screen, so that a line can be told from the wall just in front of it.
  function render(view: View, style: DrawingStyle, selection: Selection, ratio: number) {
    gl.setPixelRatio(ratio); gl.setSize(view.width, view.height, false);
    const w = Math.floor(view.width * ratio), h = Math.floor(view.height * ratio); fineness = ratio < 2 && Math.max(w, h) < 4000 ? 2 : 1; if (target.width !== w * fineness || target.height !== h * fineness) target.setSize(w * fineness, h * fineness);
    aim(view); shared.paper.value.set(w, h); shared.pixels.value = ratio;
    paint(shared.background.value, style.background); paint(shared.section.value, style.surface.section); paint(shared.selected.value, style.selection.surface); paint(shared.ink.value, style.lines.color); paint(shared.chosenInk.value, style.selection.line);
    shared.shading.value = style.surface.shading; shared.highlight.value = style.surface.highlight; shared.widths.value.set(style.lines.mark, style.lines.edge, style.lines.outline);
    // Lines keep the darkest colour under them, or the lightest on dark paper: where two meet nothing gets thicker.
    const dark = light(style.lines.color) < light(style.background); paint(shared.blank.value, dark ? '#ffffff' : style.background);
    for (const s of shown) {
      s.tones.forEach((t, i) => { paint(s.uniforms.tones.value[i], style.surface.tones[t] ?? style.surface.tones.default); s.uniforms.chosen.value[i] = selection?.object === s.object.id && (!selection.part || selection.part === s.object.parts[i]?.id) ? 1 : 0; });
      (s.meshes[2].material as THREE.ShaderMaterial).blendEquation = dark ? THREE.MinEquation : THREE.MaxEquation;
    }
    blendsLight = dark; shared.depthOnly.value = false;
    pass(codes, target, true); pass(sheet, null, true); pass(surfaces, null, false); pass(lines, null, false);
  }
  /** What is under a pixel of the last picture. */
  function pick(x: number, y: number): Selection {
    const ratio = gl.getPixelRatio() * fineness, px = Math.floor(x * ratio), py = target.height - 1 - Math.floor(y * ratio), out = new Uint8Array(4);
    if (px < 0 || py < 0 || px >= target.width || py >= target.height) return null;
    gl.readRenderTargetPixels(target, px, py, 1, 1, out); const id = out[0] + out[1] * 256 + out[2] * 65536 - 1, s = shown.find((o) => id >= o.first && id < o.first + o.object.parts.length);
    return s ? { object: s.object.id, part: s.object.parts[id - s.first].id } : null;
  }
  function depth(view: View): DepthMap {
    const ratio = Math.min(3, 4096 / Math.max(view.width, view.height)), width = Math.round(view.width * ratio), height = Math.round(view.height * ratio), fine = new THREE.WebGLRenderTarget(width, height, { minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter }), middle = aim(view), low = middle - radius, high = middle + radius, data = new Uint8Array(width * height * 4);
    shared.depthOnly.value = true; shared.range.value.set(low, high); pass(codes, fine, true); gl.readRenderTargetPixels(fine, 0, 0, width, height, data); gl.setRenderTarget(null); fine.dispose(); shared.depthOnly.value = false;
    return { width, height, ratio, at: (x, y) => { if (x < 0 || y < 0 || x >= width || y >= height) return -Infinity; const i = ((height - 1 - y) * width + x) * 4; return data[i + 3] ? low + ((data[i] + data[i + 1] / 255 + data[i + 2] / 65025) / 255) * (high - low) : -Infinity; } };
  }
  function dispose() { shown.forEach(drop); shown = []; base.dispose(); paper.geometry.dispose(); (paper.material as THREE.Material).dispose(); target.depthTexture?.dispose(); target.dispose(); gl.dispose(); gl.forceContextLoss(); }
  const count = () => ({ geometries: gl.info.memory.geometries, triangles: shown.reduce((n, s) => n + prepare(s.object.parts).corners.length / 9, 0), lines: shown.reduce((n, s) => n + prepare(s.object.parts).edgeParts.length, 0) });
  return { canvas, setObjects, render, pick, depth, dispose, count };
}
