import { bounds, dimensionAt, layout, paint, toSvg, type Mark } from './dimensions';
import type { Renderer } from './render';
import { centersOf, dimensionsOf, points, type SceneObject, type Selection } from './scene';
import { sceneSvg } from './svg';
import type { DrawingStyle } from './style';
import type { V2, V3 } from './vector';
import { fit, orbit, pan, project, basis, STANDARD_VIEWS, zoom, type StandardView, type View } from './view';

export type StageProps = {
  objects: readonly SceneObject[]; style: DrawingStyle; selected: Selection; dimensions: boolean; centers: boolean; format: (metres: number) => string;
  onSelect?: (s: Selection) => void; onDimension?: (object: string, dimension: string) => void; onView?: (v: View) => void;
};
const EDGE = { left: 26, right: 26, top: 26, bottom: 26 };

/** Holds the view and draws only when something changed. The React component gives it canvases and properties. */
export class Stage {
  view: View = { target: [0, 0, 0], ...STANDARD_VIEWS.isometric, scale: 100, width: 1, height: 1 };
  private frame = 0; private marks: Mark[] = []; private owner = new Map<string, [string, string]>(); private moving = 0; private untouched = true; private cloud: V3[] = []; private closed = false; private ink: CanvasRenderingContext2D;
  constructor(private renderer: Renderer, private overlay: HTMLCanvasElement, private props: StageProps) { this.ink = overlay.getContext('2d')!; this.load(); }

  private get font() { return getComputedStyle(this.overlay).fontFamily; }
  private load() { this.renderer.setObjects(this.props.objects); this.cloud = [...points(this.props.objects)].filter((_, i) => i % 3 === 0); }
  update(props: StageProps) {
    const old = this.props; this.props = props;
    if (old.objects !== props.objects) {
      this.load(); const same = old.objects.length === props.objects.length && old.objects.every((o, i) => o.id === props.objects[i].id);
      if (!same || this.untouched) this.view = this.fitted(this.view); if (!same) this.untouched = true;
    } else if (this.untouched && old.dimensions !== props.dimensions) this.view = this.fitted(this.view);
    this.draw();
  }
  resize(width: number, height: number) {
    if (width < 2 || height < 2) return; const first = this.view.width === 1; this.view = { ...this.view, width, height };
    if (first || this.untouched) this.view = this.fitted(this.view); this.draw(true);
  }
  private measure = (text: string, size: number) => { this.ink.setTransform(1, 0, 0, 1, 0, 0); this.ink.font = `500 ${size}px ${this.font}`; return this.ink.measureText(text).width; };
  private written(view: View): Mark[] {
    const { objects, style, format, selected } = this.props, only = selected ? objects.filter((o) => o.id === selected.object) : objects.length === 1 ? objects : [];
    this.owner.clear();
    const list = !this.props.dimensions ? [] : only.flatMap((o) => dimensionsOf(o).map((d) => { const id = `${o.id}/${d.id}`; this.owner.set(id, [o.id, d.id]); return { ...d, id }; }));
    return layout(view, list, this.props.centers ? objects.flatMap(centersOf) : [], style, format, this.measure);
  }
  /** Room for the piece and for its dimensions, which keep their size on the paper. */
  private fitted(view: View): View {
    let room = { ...EDGE }, out = fit(view, this.cloud, room);
    for (let i = 0; i < 4; i++) {
      const b = bounds(this.written(out)); if (!b) break;
      const at = basis(out); let l = Infinity, r = -Infinity, t = Infinity, u = -Infinity;
      for (const p of this.cloud) { const [x, y] = project(out, at, p); l = Math.min(l, x); r = Math.max(r, x); t = Math.min(t, y); u = Math.max(u, y); }
      room = { left: EDGE.left + Math.max(0, l - b.left), right: EDGE.right + Math.max(0, b.right - r), top: EDGE.top + Math.max(0, t - b.top), bottom: EDGE.bottom + Math.max(0, b.bottom - u) }; out = fit(out, this.cloud, room);
    }
    return out;
  }
  draw(now = false) {
    if (now) { cancelAnimationFrame(this.frame); this.frame = 0; this.paint(); } else if (!this.frame) this.frame = requestAnimationFrame(() => { this.frame = 0; this.paint(); });
  }
  private paint() {
    if (this.closed || this.view.width < 2) return;
    const { view, overlay } = this, ratio = Math.min(3, window.devicePixelRatio || 1), w = Math.round(view.width * ratio), h = Math.round(view.height * ratio);
    this.renderer.render(view, this.props.style, this.props.selected, ratio);
    if (overlay.width !== w || overlay.height !== h) { overlay.width = w; overlay.height = h; }
    this.ink.setTransform(1, 0, 0, 1, 0, 0); this.ink.clearRect(0, 0, w, h); this.marks = this.written(view); paint(this.ink, this.marks, ratio, this.font); this.props.onView?.(view);
  }
  private set(view: View) { cancelAnimationFrame(this.moving); this.view = view; this.untouched = false; this.draw(); }
  orbit(a: number, e: number) { this.set(orbit(this.view, a, e)); }
  pan(x: number, y: number) { this.set(pan(this.view, x, y)); }
  zoom(k: number, at?: V2) { this.set(zoom(this.view, k, at)); }
  fit() { this.go(this.fitted(this.view)); }
  look(name: StandardView) { this.go(this.fitted({ ...this.view, ...STANDARD_VIEWS[name] })); }
  /** Moves to a view in a third of a second, or at once for a person who asked for less motion. */
  private go(end: View) {
    cancelAnimationFrame(this.moving); this.untouched = true; const start = this.view, began = performance.now();
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) { this.view = end; this.draw(); return; }
    const turn = ((end.azimuth - start.azimuth + 540) % 360) - 180, step = (time: number) => {
      const t = Math.min(1, Math.max(0, (time - began) / 330)), k = 1 - (1 - t) ** 3, mix = (a: number, b: number) => a + (b - a) * k;
      this.view = t === 1 ? { ...end, width: this.view.width, height: this.view.height } : { ...this.view, azimuth: start.azimuth + turn * k, elevation: mix(start.elevation, end.elevation), scale: start.scale * (end.scale / start.scale) ** k, target: [0, 1, 2].map((i) => mix(start.target[i], end.target[i])) as unknown as V3 };
      this.draw(true); if (t < 1) this.moving = requestAnimationFrame(step);
    };
    this.moving = requestAnimationFrame(step);
  }
  click(at: V2) {
    const written = dimensionAt(this.marks, at), owner = written && this.owner.get(written);
    if (owner && this.props.onDimension) this.props.onDimension(...owner); else this.props.onSelect?.(this.renderer.pick(...at));
  }
  overDimension(at: V2) { return Boolean(this.props.onDimension && dimensionAt(this.marks, at)); }
  /** The next or the previous part, for the keyboard. */
  step(by: number) {
    const all = this.props.objects.flatMap((o) => o.parts.map((p) => ({ object: o.id, part: p.id }))), s = this.props.selected; if (!all.length) return;
    const i = s ? all.findIndex((x) => x.object === s.object && (!s.part || x.part === s.part)) : by > 0 ? -1 : 0; this.props.onSelect?.(all[(i + by + all.length) % all.length]);
  }
  async png(ratio = 3): Promise<Blob> {
    const { width, height } = this.view, k = Math.min(ratio, 8000 / Math.max(width, height)), out = document.createElement('canvas'); out.width = Math.floor(width * k); out.height = Math.floor(height * k);
    const ink = out.getContext('2d')!; this.renderer.render(this.view, this.props.style, null, k); ink.drawImage(this.canvas, 0, 0); paint(ink, this.marks, k, this.font); this.draw(true);
    return new Promise((done, fail) => out.toBlob((b) => (b ? done(b) : fail(new Error('The browser could not make the picture.'))), 'image/png'));
  }
  svg(title: string): string {
    const map = this.renderer.depth(this.view), text = sceneSvg(this.props.objects, this.view, map, this.props.style, title, toSvg(this.marks, 'Arial, Helvetica, sans-serif')); this.draw(true); return text;
  }
  get canvas() { return this.renderer.canvas; }
  close() { this.closed = true; cancelAnimationFrame(this.frame); cancelAnimationFrame(this.moving); this.renderer.dispose(); }
}
