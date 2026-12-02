"""Builds the report's flow diagrams as HTML (boxes + arrows) in the style of Figures 5.6-5.10.

Each figure in figures.py is a canvas size, a list of boxes and a list of arrows. build() writes
<name>.html next to this file; render.ps1 turns each into a PNG with Edge (headless, 2x scale -> 1836 px wide).
"""
import html
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTH = 918  # CSS pixels; rendered at 2x

STYLES = {  # fill, border
    'grey': ('#F3F3F4', '#BDBDBD'),
    'lavender': ('#F3EFFB', '#B39DDB'),
    'yellow': ('#FFF6E5', '#E0B04A'),
    'red': ('#FCEBEC', '#E59A9A'),
    'green': ('#E8F6EF', '#7CC4A0'),
    'blue': ('#EAF1FB', '#7FA3E0'),
}
ARROW = '#6A55A6'


def nobreak(text):
    """Keep hyphenated words and number ranges (0-3, 03-7627, DTLS-SRTP) on one line."""
    return re.sub(r'(\S*\w-\w\S*)', r'<span style="white-space:nowrap">\1</span>', text)


def box(x, y, w, h, title, lines, style='lavender', size=13.5, flow=True):
    """flow=True: the lines are one paragraph that wraps naturally; False: each line stays on its own line."""
    return dict(x=x, y=y, w=w, h=h, title=title, lines=lines, style=style, size=size, flow=flow)


def arrow(x1, y1, x2, y2, label=None, lx=None, ly=None, via=None):
    """Straight arrow, or an elbow through the points in `via`."""
    return dict(pts=[(x1, y1)] + list(via or []) + [(x2, y2)], label=label, lx=lx, ly=ly)


def note(x, y, w, text, size=12.5, align='left', bold=False):
    return dict(x=x, y=y, w=w, text=text, size=size, align=align, bold=bold)


def build(name, height, boxes, arrows, notes=()):
    parts = [f"""<!doctype html><html><head><meta charset="utf-8"><style>
html, body {{ margin: 0; background: #fff; width: {WIDTH}px; height: {height}px; overflow: hidden; }}
body {{ position: relative; font-family: Arial, Helvetica, sans-serif; }}
.b {{ position: absolute; box-sizing: border-box; border: 2px solid; border-radius: 9px; padding: 9px 10px;
      display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; }}
.b h3 {{ margin: 0 0 5px; font-size: 15.5px; color: #1f1f1f; }}
.b p {{ margin: 0; color: #4d4d4d; line-height: 1.32; text-wrap: balance; }}
.n {{ position: absolute; color: #4d4d4d; line-height: 1.3; }}
svg {{ position: absolute; left: 0; top: 0; }}
.lbl {{ font-size: 11.5px; fill: #555; }}
</style></head><body>"""]
    for b in boxes:
        fill, border = STYLES[b['style']]
        body = ('<br>' if not b['flow'] else ' ').join(nobreak(html.escape(t)) for t in b['lines'])
        parts.append(f'<div class="b" style="left:{b["x"]}px;top:{b["y"]}px;width:{b["w"]}px;height:{b["h"]}px;'
                     f'background:{fill};border-color:{border}"><h3>{html.escape(b["title"])}</h3>'
                     f'<p style="font-size:{b["size"]}px">{body}</p></div>')
    for n in notes:
        weight = 'font-weight:bold;color:#333;' if n['bold'] else ''
        parts.append(f'<div class="n" style="left:{n["x"]}px;top:{n["y"]}px;width:{n["w"]}px;font-size:{n["size"]}px;'
                     f'text-align:{n["align"]};{weight}">{"<br>".join(html.escape(t) for t in n["text"].split(chr(10)))}</div>')
    svg = [f'<svg width="{WIDTH}" height="{height}"><defs><marker id="h" markerWidth="9" markerHeight="9" refX="7.5" refY="4.5" '
           f'orient="auto"><path d="M0,0 L9,4.5 L0,9 z" fill="{ARROW}"/></marker></defs>']
    for a in arrows:
        pts = ' '.join(f'{x},{y}' for x, y in a['pts'])
        svg.append(f'<polyline points="{pts}" fill="none" stroke="{ARROW}" stroke-width="1.8" marker-end="url(#h)"/>')
        if a['label']:
            (x1, y1), (x2, y2) = a['pts'][0], a['pts'][-1]
            lx = a['lx'] if a['lx'] is not None else (x1 + x2) / 2
            ly = a['ly'] if a['ly'] is not None else (y1 + y2) / 2 - 6
            svg.append(f'<text class="lbl" x="{lx}" y="{ly}" text-anchor="middle">{html.escape(a["label"])}</text>')
    svg.append('</svg>')
    parts.append(''.join(svg))
    parts.append('</body></html>')
    with open(os.path.join(HERE, name + '.html'), 'w', encoding='utf-8') as f:
        f.write(''.join(parts))
    return name, height
