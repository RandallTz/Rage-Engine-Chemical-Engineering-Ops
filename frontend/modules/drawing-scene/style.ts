/** How a scene is drawn. A style is data: it never changes a shape or a dimension. Widths and text sizes are in CSS pixels. */
export type DrawingStyle = {
  name: string;
  background: string;
  surface: {
    /** Colour of a part by its tone; `default` for the others. */
    tones: Record<string, string> & { default: string };
    /** Colour of a cut through the material. */
    section: string;
    /** 0 leaves every face with its flat colour; 1 is full shading. */
    shading: number;
    highlight: number;
  };
  lines: { color: string; /** Outline of a part. */ outline: number; /** Sharp edge inside the outline. */ edge: number; /** Seam or other mark on a surface. */ mark: number };
  dimensions: { color: string; text: string; width: number; size: number; arrow: number };
  centerLines: { color: string; width: number };
  selection: { surface: string; line: string };
};

/** A page of a drafting textbook: white faces, thin dark lines, blue dimensions. */
export const DRAWING: DrawingStyle = {
  name: 'Technical drawing', background: '#f7f7f4',
  surface: { tones: { default: '#ffffff' }, section: '#c9ced3', shading: 0.045, highlight: 0 },
  lines: { color: '#15181b', outline: 1.55, edge: 1.15, mark: 0.7 },
  dimensions: { color: '#1f62c9', text: '#1f62c9', width: 1, size: 14, arrow: 9 },
  centerLines: { color: '#7d8894', width: 0.8 },
  selection: { surface: '#dce9fb', line: '#0d47a1' },
};
/** Painted steel under one light. */
export const SHADED: DrawingStyle = {
  name: 'Shaded', background: '#e9ecee',
  surface: { tones: { default: '#b9c2c9', shell: '#aebac3', jacket: '#d2b48c', internal: '#8fa9bd', drive: '#4e7fa8', support: '#8a8f94', fitting: '#c4cacf' }, section: '#d8694a', shading: 0.85, highlight: 0.22 },
  lines: { color: '#2b3338', outline: 1, edge: 0.6, mark: 0.4 },
  dimensions: { color: '#1b2a34', text: '#1b2a34', width: 1, size: 14, arrow: 9 },
  centerLines: { color: '#5d6c76', width: 0.8 },
  selection: { surface: '#f2c14e', line: '#5a3d00' },
};
/** White lines on blue paper. */
export const BLUEPRINT: DrawingStyle = {
  name: 'Blueprint', background: '#174a7c',
  surface: { tones: { default: '#1b5188' }, section: '#4f86b8', shading: 0.12, highlight: 0 },
  lines: { color: '#ffffff', outline: 1.5, edge: 1.05, mark: 0.6 },
  dimensions: { color: '#bfe0ff', text: '#e6f3ff', width: 0.9, size: 14, arrow: 9 },
  centerLines: { color: '#8fb9de', width: 0.8 },
  selection: { surface: '#2f74b5', line: '#ffe08a' },
};
export const STYLES = { drawing: DRAWING, shaded: SHADED, blueprint: BLUEPRINT } as const;
export type StyleName = keyof typeof STYLES;
export const rgb = (hex: string): [number, number, number] => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as [number, number, number];
export const light = (hex: string) => { const [r, g, b] = rgb(hex); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
