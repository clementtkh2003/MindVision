"""Small SVG drawing helper for the report's flow charts and UML-style diagrams (figures_design.py). It has the shapes
that figgen.py does not: diamonds, ovals, data stores, actors and labels on lines. Colours are figgen's."""
import html, os
from figgen import ARROW, HERE, STYLES

TXT = '#2a2a2a'
# Arial character widths (1/1000 em), for the white space behind a label on a line
_W = dict(zip("abcdefghijklmnopqrstuvwxyz", (556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500)))


def text_width(t, size):
    return sum(_W.get(c, 278 if c in " .,:;'()-/" else 556 if c.isdigit() else 680) for c in t) * size / 1000


class Fig:
    def __init__(self, name, w, h):
        self.name, self.w, self.h, self.back, self.front = name, w, h, [], []

    def text(self, x, y, lines, size=13, bold=False, anchor='middle', color=TXT, italic=False, back=None):
        """Lines centred vertically on y. back: fill of a box behind the text (labels on lines)."""
        lines = [lines] if isinstance(lines, str) else lines
        lh = size * 1.25; y0 = y - lh * (len(lines) - 1) / 2 + size * 0.35
        if back:
            tw = max(text_width(t, size) for t in lines) + 10
            self.front.append(f'<rect x="{x - tw / 2}" y="{y - lh * len(lines) / 2}" width="{tw}" height="{lh * len(lines)}" fill="{back}"/>')
        for i, t in enumerate(lines):
            look = (' font-weight="bold"' if bold else '') + (' font-style="italic"' if italic else '')
            self.front.append(f'<text x="{x}" y="{y0 + i * lh:.1f}" font-size="{size}" text-anchor="{anchor}" fill="{color}"{look}>{html.escape(t)}</text>')

    def shape(self, svg):
        self.front.append(svg)

    def _body(self, cx, cy, title, lines, size):
        t = [title] if isinstance(title, str) else list(title)
        ts, lh = size + (1 if lines else 0), size * 1.28
        total = len(t) * ts * 1.25 + len(lines) * lh + (3 if lines else 0)
        y = cy - total / 2
        for s in t:
            if s: self.text(cx, y + ts * 0.62, s, ts, bool(lines))
            y += ts * 1.25 if s else 0
        y += 3
        for s in lines:
            self.text(cx, y + lh / 2, s, size, color='#4d4d4d'); y += lh

    def box(self, x, y, w, h, title, lines=(), style='lavender', size=13, r=8):
        f, b = STYLES[style]
        self.shape(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{f}" stroke="{b}" stroke-width="1.8"/>')
        self._body(x + w / 2, y + h / 2, title, list(lines), size)

    def oval(self, x, y, w, h, title, style='grey', size=13):
        f, b = STYLES[style]
        self.shape(f'<ellipse cx="{x + w / 2}" cy="{y + h / 2}" rx="{w / 2}" ry="{h / 2}" fill="{f}" stroke="{b}" stroke-width="1.8"/>')
        self._body(x + w / 2, y + h / 2, title, [], size)

    def diamond(self, x, y, w, h, title, style='yellow', size=12.5):
        f, b = STYLES[style]; cx, cy = x + w / 2, y + h / 2
        self.shape(f'<polygon points="{cx},{y} {x + w},{cy} {cx},{y + h} {x},{cy}" fill="{f}" stroke="{b}" stroke-width="1.8"/>')
        self._body(cx, cy, title, [], size)

    def store(self, x, y, w, h, sid, name, size=12.5):
        f, b = STYLES['blue']
        self.shape(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{f}"/><path d="M{x + w},{y} H{x} V{y + h} H{x + w} M{x + 32},{y} V{y + h}" '
                   f'fill="none" stroke="{b}" stroke-width="1.6"/>')
        self.text(x + 16, y + h / 2, sid, size, True); self.text(x + 32 + (w - 32) / 2, y + h / 2, name, size)

    def actor(self, cx, y, name):
        self.shape(f'<g stroke="{ARROW}" stroke-width="2" fill="none"><circle cx="{cx}" cy="{y + 11}" r="10" fill="#fff"/><path d="M{cx},{y + 21} V{y + 50} '
                   f'M{cx - 18},{y + 32} H{cx + 18} M{cx},{y + 50} L{cx - 15},{y + 72} M{cx},{y + 50} L{cx + 15},{y + 72}"/></g>')
        self.text(cx, y + 86, name, 13, True)

    def line(self, pts, label=None, at=None, head=True, dash=False, size=12, both=False, color=ARROW, width=1.6):
        p = ' '.join(f'{x},{y}' for x, y in pts)
        look = (' stroke-dasharray="5,4"' if dash else '') + (' marker-end="url(#h)"' if head else '') + (' marker-start="url(#s)"' if both else '')
        self.back.append(f'<polyline points="{p}" fill="none" stroke="{color}" stroke-width="{width}"{look}/>')
        if label:
            if at is None:
                (x1, y1), (x2, y2) = pts[0], pts[-1]; at = ((x1 + x2) / 2, (y1 + y2) / 2)
            self.text(at[0], at[1], label, size, color='#444', back='#fff')

    def save(self):
        body = (f'<!doctype html><html><head><meta charset="utf-8"><style>html,body{{margin:0;background:#fff;width:{self.w}px;height:{self.h}px;overflow:hidden}}'
                f'text{{font-family:Arial,Helvetica,sans-serif}}</style></head><body><svg width="{self.w}" height="{self.h}">'
                f'<defs><marker id="h" markerWidth="9" markerHeight="9" refX="7.5" refY="4.5" orient="auto" markerUnits="userSpaceOnUse"><path d="M0,0 L9,4.5 L0,9 z" fill="{ARROW}"/></marker>'
                f'<marker id="s" markerWidth="9" markerHeight="9" refX="1.5" refY="4.5" orient="auto" markerUnits="userSpaceOnUse"><path d="M9,0 L0,4.5 L9,9 z" fill="{ARROW}"/></marker></defs>'
                + ''.join(self.back) + ''.join(self.front) + '</svg></body></html>')
        with open(os.path.join(HERE, self.name + '.html'), 'w', encoding='utf-8') as f:
            f.write(body)
        print(f'{self.name} {self.h} {self.w}')
