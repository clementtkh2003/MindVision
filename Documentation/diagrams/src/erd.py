"""Figure 4.19 (4.18 until 29 Dec 2026, hence the file name fig4_18_erd), the entity relationship diagram, drawn from webapp/schema.sql (17 Dec 2026; it replaced the Project 1
design, which had 14 entities including an Admin table the system never had).
25 Dec 2026: laid out again for the 21 tables. The PNG in this folder and the figure in the report still show the 16
tables of 17 Dec until the client safety features are described there.

Every table and column comes from schema.sql, which this script reads, so a column added there appears here; the
layout (which column of the page a table sits in, and where each line runs) is set below. Crow's-foot notation:
|| exactly one, o| zero or one, o< zero or many. A line runs from the foreign key's row to the table it refers to.
Run: webapp/venv/Scripts/python.exe -I Documentation/diagrams/src/erd.py   then
     render.ps1 "fig4_18_erd <height> <width>"   (the line this script prints)"""
import html
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, '..', '..', '..', 'webapp', 'schema.sql')
NAME = 'fig4_18_erd'

# ---------------------------------------------------------------- columns and keys from schema.sql
tables, fks = {}, {}
for name, body in re.findall(r'CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);', open(SCHEMA, encoding='utf-8').read(), re.S):
    cols, keys = [], {}
    both = re.search(r'PRIMARY KEY \(([^)]+)\)', body)               # a key made of two columns (CounselorHours)
    both = [c.strip() for c in both.group(1).split(',')] if both else []
    for line in body.split('\n'):
        line = line.split('--')[0].strip().rstrip(',')
        if line.startswith('PRIMARY KEY ('):
            continue
        m = re.match(r'FOREIGN KEY\((\w+)\) REFERENCES (\w+)\((\w+)\)', line)
        if m:
            keys[m.group(1)] = m.group(2)
        elif line:
            col = line.split()[0]
            cols.append((col, 'PRIMARY KEY' in line or col in both))
    tables[name] = cols
    fks[name] = keys
assert len(tables) == 21, sorted(tables)

W, HEAD, ROW, KEYW = 214, 24, 16, 38          # table width, header and row height, key column width
COLX = {'A': 12, 'B': 304, 'C': 610, 'D': 902}
CANVAS_W = 1166

# table -> (page column, top); the top 34 px carry the two Triage History lines
PLACE = {
    'AuthCode': ('A', 34), 'ResourceLibrary': ('A', 226), 'Notification': ('A', 470), 'EmailOutbox': ('A', 662),
    'SystemIncident': ('A', 926),
    'User': ('B', 34), 'RecordAccessLog': ('B', 294), 'Appointment': ('B', 470), 'Feedback': ('B', 672), 'Chat': ('B', 852),
    'Client': ('C', 34), 'ClinicalProgress': ('C', 284), 'Counselor': ('C', 470), 'SafetyPlan': ('C', 672),
    'CounselorHours': ('C', 826), 'CounselorLeave': ('C', 962),
    'ClinicalAssessment': ('D', 34), 'AIRiskProfile': ('D', 226), 'TriageRecord': ('D', 480), 'TriageHistory': ('D', 784),
    'SystemHealthLog': ('D', 1024),
}
assert set(PLACE) == set(tables)


def geom(t):
    col, top_ = PLACE[t]
    return COLX[col], top_, W, HEAD + ROW * len(tables[t]) + 6


def y(t, col):
    i = [c for c, _ in tables[t]].index(col)
    return geom(t)[1] + HEAD + ROW * i + ROW / 2


def left(t):
    return geom(t)[0]


def right(t):
    x, _, w, _ = geom(t)
    return x + w


def top(t):
    return geom(t)[1]


def bottom(t):
    _, y_, _, h = geom(t)
    return y_ + h


def cx(t, frac=0.5):
    x, _, w, _ = geom(t)
    return x + w * frac


# ---------------------------------------------------------------- relationships
# (child, fk column, child end, parent end, points from the child's side to the parent's side, label, label position)
R = []


def rel(child, fk, cend, pend, pts, label, lpos=None, anchor='middle'):
    assert fks[child].get(fk) in tables, (child, fk)
    R.append(dict(child=child, fk=fk, cend=cend, pend=pend, pts=pts, label=label, lpos=lpos, anchor=anchor))


def straight(child, fk, cend, pend, label, to_left=True):
    """Child on the right of its parent (to_left) or on its left, joined by one horizontal line at the key's row."""
    parent = fks[child][fk]
    yy = y(child, fk)
    assert top(parent) + HEAD < yy < bottom(parent), (child, fk)
    pts = [(left(child), yy), (right(parent), yy)] if to_left else [(right(child), yy), (left(parent), yy)]
    rel(child, fk, cend, pend, pts, label)


def vertical(child, fk, cend, pend, label, frac=0.3):
    """Child directly below its parent in the same column."""
    parent = fks[child][fk]
    x = cx(child, frac)
    rel(child, fk, cend, pend, [(x, top(child)), (x, bottom(parent))], label, (x + 12, (top(child) + bottom(parent)) / 2 + 4), 'start')


def elbow(child, fk, cend, pend, lane, target_y, label, lpos, from_right=True):
    """Out of the child's side at the key's row, along a lane between two page columns, into the parent at target_y."""
    parent = fks[child][fk]
    yy = y(child, fk)
    cxs = right(child) if from_right else left(child)
    pxs = left(parent) if cxs <= left(parent) else right(parent)
    rel(child, fk, cend, pend, [(cxs, yy), (lane, yy), (lane, target_y), (pxs, target_y)], label, lpos)


# lanes: A|B x 226..304, B|C 518..610, C|D 824..902
straight('AuthCode', 'user_id', 'many0', 'one', 'Has', to_left=False)
elbow('ResourceLibrary', 'user_id', 'many0', 'zero_one', 247, 120, 'Uploads', (244, 214))
elbow('Notification', 'user_id', 'many0', 'one', 257, 150, 'Receives', (250, 440))
elbow('EmailOutbox', 'user_id', 'many0', 'one', 267, 180, 'Is sent', (260, 648))
elbow('Chat', 'user_id', 'many0', 'one', 277, 210, 'Owns', (275, 842), from_right=False)
straight('Notification', 'appointment_id', 'many0', 'zero_one', 'About', to_left=False)
vertical('RecordAccessLog', 'user_id', 'many0', 'one', 'Opened by')
elbow('RecordAccessLog', 'client_id', 'many0', 'one', 542, 120, 'Visits to', (544, 288))
elbow('Appointment', 'client_id', 'many0', 'one', 555, 150, 'Books', (553, 440))
elbow('Feedback', 'client_id', 'many0', 'one', 568, 180, 'Writes', (560, 656))
vertical('Feedback', 'appoint_id', 'zero_one', 'one', 'Rates')
straight('Client', 'user_id', 'zero_one', 'one', 'is a')
elbow('Counselor', 'user_id', 'zero_one', 'one', 582, 234, 'is a', (584, 456), from_right=False)
straight('Appointment', 'counselor_id', 'many0', 'one', 'Holds', to_left=False)
elbow('Chat', 'counselor_id', 'many0', 'zero_one', 578, 596, 'Talks to', (556, 842))
vertical('ClinicalProgress', 'client_id', 'many0', 'one', 'About')
rel('ClinicalProgress', 'counselor_id', 'many0', 'one',
    [(cx('ClinicalProgress', 0.3), bottom('ClinicalProgress')), (cx('ClinicalProgress', 0.3), top('Counselor'))], 'Writes',
    (cx('ClinicalProgress', 0.3) + 12, (bottom('ClinicalProgress') + top('Counselor')) / 2 + 4), 'start')
vertical('SafetyPlan', 'counselor_id', 'many0', 'one', 'Writes')
elbow('SafetyPlan', 'client_id', 'many0', 'one', 851, 200, 'Has', (853, 656))
elbow('CounselorHours', 'counselor_id', 'many0', 'one', 866, 604, 'Works', (864, 806))
elbow('CounselorLeave', 'counselor_id', 'many0', 'one', 588, 614, 'Takes', (590, 952), from_right=False)
straight('ClinicalAssessment', 'client_id', 'many0', 'one', 'Submits')
elbow('AIRiskProfile', 'client_id', 'many0', 'one', 880, 110, 'Has', (878, 290), from_right=False)
elbow('TriageRecord', 'client_id', 'many0', 'one', 866, 140, 'Cases', (868, 470), from_right=False)
straight('TriageRecord', 'counselor_id', 'many0', 'zero_one', 'Owns')
vertical('AIRiskProfile', 'ca_id', 'zero_one', 'one', 'Result of', frac=0.5)
vertical('TriageRecord', 'risk_profile_id', 'many0', 'zero_one', 'Opened by', frac=0.5)
vertical('TriageHistory', 'triage_id', 'many0', 'zero_one', 'Logs', frac=0.5)
ty = y('TriageHistory', 'client_id')
rel('TriageHistory', 'client_id', 'many0', 'one',
    [(right('TriageHistory'), ty), (1137, ty), (1137, 18), (cx('Client', 0.85), 18), (cx('Client', 0.85), top('Client'))],
    'Timeline of', (974, 31))
ay = y('TriageHistory', 'history_actor_id')
rel('TriageHistory', 'history_actor_id', 'many0', 'zero_one',
    [(right('TriageHistory'), ay), (1152, ay), (1152, 6), (cx('User', 0.75), 6), (cx('User', 0.75), top('User'))],
    'Acted by', (640, 17))

fk_set = {(r['child'], r['fk']) for r in R}
want = {(t, c) for t in fks for c in fks[t]}
assert fk_set == want, (want - fk_set, fk_set - want)


# ---------------------------------------------------------------- drawing
def end_marks(x, y, dx, dy, kind):
    """Crow's-foot symbol at (x, y) on a table side; (dx, dy) points away from the table."""
    px, py = -dy, dx                     # perpendicular
    out = []

    def bar(d):
        cx_, cy_ = x + dx * d, y + dy * d
        out.append(f'<line x1="{cx_ + px * 6}" y1="{cy_ + py * 6}" x2="{cx_ - px * 6}" y2="{cy_ - py * 6}"/>')

    def circle(d):
        out.append(f'<circle cx="{x + dx * d}" cy="{y + dy * d}" r="4" fill="#fff"/>')
    if kind == 'one':
        bar(7); bar(12)
    elif kind == 'zero_one':
        bar(7); circle(17)
    elif kind == 'many0':
        tip = (x + dx * 11, y + dy * 11)
        for s in (-1, 0, 1):
            out.append(f'<line x1="{x + px * 6 * s}" y1="{y + py * 6 * s}" x2="{tip[0]}" y2="{tip[1]}"/>')
        circle(16)
    return out


def direction(p, q):
    dx, dy = q[0] - p[0], q[1] - p[1]
    n = abs(dx) + abs(dy)
    return (dx / n, dy / n) if n else (1, 0)


parts = []
height = max(bottom(t) for t in tables) + 12
parts.append(f"""<!doctype html><html><head><meta charset="utf-8"><style>
html, body {{ margin: 0; background: #fff; width: {CANVAS_W}px; height: {height}px; overflow: hidden; }}
body {{ position: relative; font-family: Arial, Helvetica, sans-serif; }}
.t {{ position: absolute; box-sizing: border-box; border: 1.6px solid #8E7CC3; background: #fff; }}
.t h3 {{ margin: 0; height: {HEAD}px; line-height: {HEAD}px; text-align: center; font-size: 13px; color: #1f1f1f;
        background: #EDE7F8; border-bottom: 1.4px solid #8E7CC3; }}
.r {{ display: flex; height: {ROW}px; line-height: {ROW}px; font-size: 11.2px; color: #333; }}
.k {{ width: {KEYW}px; flex: none; text-align: center; font-weight: bold; font-size: 9.6px; color: #5B4A99;
     border-right: 1px solid #D9D2EE; }}
.c {{ padding-left: 6px; white-space: nowrap; }}
.pk .c {{ font-weight: bold; text-decoration: underline; }}
.sep {{ border-top: 1px solid #D9D2EE; }}
svg {{ position: absolute; left: 0; top: 0; overflow: visible; }}
.lbl {{ font-size: 10.5px; fill: #555; font-style: italic; }}
</style></head><body>""")
for t, cols in tables.items():
    x, top_, w, h = geom(t)
    rows = []
    for i, (c, pk) in enumerate(cols):
        key = ('PK' if pk else '') + (',FK' if pk and c in fks[t] else 'FK' if c in fks[t] else '')
        cls = 'r pk' if pk else 'r'
        sep = ' sep' if i > 0 and cols[i - 1][1] and not pk else ''
        rows.append(f'<div class="{cls}{sep}"><div class="k">{key}</div><div class="c">{html.escape(c)}</div></div>')
    parts.append(f'<div class="t" style="left:{x}px;top:{top_}px;width:{w}px;height:{h}px"><h3>{t}</h3>{"".join(rows)}</div>')

svg = [f'<svg width="{CANVAS_W}" height="{height}"><g stroke="#4A4A4A" stroke-width="1.3" fill="none">']
labels = []
for r in R:
    pts = r['pts']
    svg.append('<polyline points="' + ' '.join(f'{a},{b}' for a, b in pts) + '"/>')
    svg += end_marks(*pts[0], *direction(pts[0], pts[1]), r['cend'])
    svg += end_marks(*pts[-1], *direction(pts[-1], pts[-2]), r['pend'])
    if r['label']:
        if r['lpos']:
            lx, ly = r['lpos']
        else:
            (x1, y1), (x2, y2) = pts[0], pts[-1]
            lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 - 5
        labels.append(f'<text class="lbl" x="{lx}" y="{ly}" text-anchor="{r["anchor"]}" stroke="#fff" stroke-width="3" '
                      f'paint-order="stroke">{html.escape(r["label"])}</text>')
svg.append('</g>')
svg += labels
svg.append('</svg>')
parts.append(''.join(svg))
parts.append('</body></html>')
with open(os.path.join(HERE, NAME + '.html'), 'w', encoding='utf-8') as f:
    f.write(''.join(parts))
print(f'{NAME} {height} {CANVAS_W}')
