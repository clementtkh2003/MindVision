# -*- coding: utf-8 -*-
"""Builds the A0 FYP2 poster from the faculty template (FYP Development Poster.pptx, the System variant).
Keeps the template's header, logos, orange bar and dark right column; replaces the placeholder text, pictures and
table with MindVision's content. Every number comes from Documentation/FYP 2.docx (run 13, 14 Dec 2026; Figures 2 and 4 redone 17 Dec 2026 for the Phase 2 consultation rule; Figure 2 retaken 20 Dec 2026 for the case cards; Figures 2 and 3 retaken 25 Dec 2026 with the client safety features, journals profiled by run 13).
Text heights are measured with the installed TrueType fonts (PIL) so the sections stack without overlapping.
Usage: python -I build_poster.py <template.pptx> <out.pptx> <assets_dir>
  assets_dir holds fig1.png .. fig5.png (prepared by prep_poster_images.py)."""
import copy, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pylib'))
from lxml import etree
from PIL import ImageFont
from pptx import Presentation
from pptx.util import Cm, Pt, Emu
from pptx.oxml.ns import qn

TEMPLATE, OUT, ASSETS = sys.argv[1:4]
FONTS = r'C:\Windows\Fonts'
NAVY, BODY, WHITE, BLACK = '0F3750', '383838', 'FFFFFF', '000000'
ORANGE = 'scheme:accent6:75000'          # the template's orange (accent6, luminance 75%)
HEAD_FONT, BODY_FONT, NAME_FONT, TITLE_FONT = 'Segoe UI', 'Tahoma', 'Segoe UI Light', 'Segoe UI Black'
FONT_FILES = {('Segoe UI', True): 'segoeuib.ttf', ('Segoe UI', False): 'segoeui.ttf',
              ('Tahoma', False): 'tahoma.ttf', ('Tahoma', True): 'tahomabd.ttf',
              ('Segoe UI Black', True): 'seguibl.ttf', ('Segoe UI Black', False): 'seguibl.ttf',
              ('Segoe UI Light', False): 'seguili.ttf', ('Segoe UI Light', True): 'seguili.ttf'}
LINE = {'Segoe UI': 1.33, 'Tahoma': 1.207, 'Segoe UI Black': 1.33, 'Segoe UI Light': 1.33}   # line height / size
_font_cache = {}


def font(name, bold, size):
    key = (name, bold, size)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(os.path.join(FONTS, FONT_FILES[(name, bold)]), int(size * 20))
    return _font_cache[key]


def text_width_pt(s, name, bold, size, spc=0):
    """Width in points (PIL works at 20 units per point)."""
    return font(name, bold, size).getlength(s) / 20 + spc * len(s)


# ---------------------------------------------------------------- paragraphs
# A paragraph: dict(runs=[(text, style)], align='just'|'l'|'ctr', bullet=False, before=0 (pt), indent=0 (cm))
# style: dict(font, size, bold, italic, color, spc)

def para_lines(p, width_cm):
    avail = (width_cm - p.get('indent', 0)) / 2.54 * 72
    words = []                       # (word, style) with the space that follows it
    for text, st in p['runs']:
        parts = text.split(' ')
        for i, w in enumerate(parts):
            if w == '' and i > 0:
                continue
            words.append((w, st, i < len(parts) - 1 or text.endswith(' ')))
    lines, cur = 1, 0.0
    for w, st, sp in words:
        ww = text_width_pt(w, st['font'], st.get('bold', False), st['size'], st.get('spc', 0))
        sw = text_width_pt(' ', st['font'], st.get('bold', False), st['size'], st.get('spc', 0))
        if cur > 0 and cur + ww > avail:
            lines += 1
            cur = 0.0
        cur += ww + (sw if sp else 0)
    return lines


def paras_height_cm(paras, width_cm):
    h = 0.0
    for p in paras:
        size = max(st['size'] for _, st in p['runs'])
        lh = p.get('line_pt') or LINE[p['runs'][0][1]['font']] * size
        h += p.get('before', 0) + para_lines(p, width_cm) * lh
    return h / 72 * 2.54


def set_color(parent, color):
    fill = etree.SubElement(parent, qn('a:solidFill'))
    if color.startswith('scheme:'):
        _, name, lum = color.split(':')
        sc = etree.SubElement(fill, qn('a:schemeClr'), val=name)
        etree.SubElement(sc, qn('a:lumMod'), val=lum)
    else:
        etree.SubElement(fill, qn('a:srgbClr'), val=color)


def write_paras(txBody, paras):
    for old in txBody.findall(qn('a:p')):
        txBody.remove(old)
    for p in paras:
        ap = etree.SubElement(txBody, qn('a:p'))
        ppr = etree.SubElement(ap, qn('a:pPr'), algn=p.get('align', 'just'))
        if p.get('indent'):
            emu = int(Cm(p['indent']))
            ppr.set('marL', str(emu))
            ppr.set('indent', str(-emu))
        if p.get('line_pt'):
            ls = etree.SubElement(ppr, qn('a:lnSpc'))
            etree.SubElement(ls, qn('a:spcPts'), val=str(int(p['line_pt'] * 100)))
        if p.get('before'):
            sb = etree.SubElement(ppr, qn('a:spcBef'))
            etree.SubElement(sb, qn('a:spcPts'), val=str(int(p['before'] * 100)))
        if p.get('bullet'):
            st0 = p['runs'][0][1]
            set_color(ppr, p.get('bullet_color', st0['color']))
            ppr[-1].tag = qn('a:buClr')
            etree.SubElement(ppr, qn('a:buFont'), typeface='Arial')
            etree.SubElement(ppr, qn('a:buChar'), char='\u2022')
        else:
            etree.SubElement(ppr, qn('a:buNone'))
        for text, st in p['runs']:
            r = etree.SubElement(ap, qn('a:r'))
            rpr = etree.SubElement(r, qn('a:rPr'), lang='en-GB', sz=str(int(st['size'] * 100)),
                                   b='1' if st.get('bold') else '0', i='1' if st.get('italic') else '0',
                                   dirty='0')
            if st.get('spc'):
                rpr.set('spc', str(int(st['spc'] * 100)))
            set_color(rpr, st['color'])
            for tag in ('a:latin', 'a:ea', 'a:cs'):
                etree.SubElement(rpr, qn(tag), typeface=st['font'])
            etree.SubElement(r, qn('a:t')).text = text


def add_textbox(slide, name, x, y, w, paras, h=None):
    h = h if h is not None else paras_height_cm(paras, w)
    tb = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h + 0.05))
    tb.name = name
    body = tb.text_frame._txBody
    bp = body.find(qn('a:bodyPr'))
    for k in ('lIns', 'tIns', 'rIns', 'bIns'):
        bp.set(k, '0')
    bp.set('wrap', 'square')
    for ch in list(bp):
        bp.remove(ch)
    etree.SubElement(bp, qn('a:noAutofit'))
    write_paras(body, paras)
    return h


def S(size, color=BODY, bold=False, font_name=BODY_FONT, italic=False, spc=0):
    return dict(font=font_name, size=size, bold=bold, color=color, italic=italic, spc=spc)


def heading(text, color=NAVY, size=44):
    return [dict(runs=[(text, S(size, color, True, HEAD_FONT, spc=2.83))], align='l')]


def body(text, color=BODY, size=28, before=0):
    return dict(runs=[(text, S(size, color))], align='just', before=before)


def bullet(text, color=BODY, size=28, before=8, label=None, label_color=None):
    runs = []
    if label:
        runs.append((label + ' ', S(size, label_color or color, True)))
    runs.append((text, S(size, color)))
    return dict(runs=runs, align='just', before=before, bullet=True, indent=0.9)


def caption(text, color=BLACK, align='l'):
    return [dict(runs=[(text, S(24, color, True))], align=align)]


# ---------------------------------------------------------------- content
TITLE = 'MINDVISION: AI-ASSISTED PSYCHOLOGICAL RISK PROFILING SYSTEM'
NAMES = ['CLEMENT TAN KAI HSUEH, ASSOC. PROF. DR. NG GIAP WENG',
         'FACULTY OF COMPUTING AND INFORMATICS', 'UNIVERSITI MALAYSIA SABAH']

INTRO = [body(
    "Depression among Malaysian adults doubled from 2.3% in 2019 to 4.6% in 2023, about one million people, while "
    "the country has 1.27 psychiatrists per 100,000 residents. MindVision is a web-based decision-support system "
    "that helps counselors reach the clients at greatest risk sooner while keeping their records private: clients "
    "write journals and complete check-in questionnaires, an AI model reads each journal, and a counselor makes "
    "every decision.")]

PROBLEM = [
    body("Intake queues are ordered by arrival time, so a client at acute risk may wait behind routine cases. "
         "Questionnaires are completed only now and then and capture only what the client chooses to report, and "
         "mental health records are sensitive personal data under the Personal Data Protection (Amendment) Act 2024."),
    bullet("To identify validated psychological assessment tools and language techniques on which to base an AI "
           "risk profiling model.", label='Objective 1:', label_color=NAVY, before=14),
    bullet("To develop a secure, multi-portal web system with a Flask backend and a deep-learning profiling engine "
           "in TensorFlow.", label='Objective 2:', label_color=NAVY),
    bullet("To evaluate the system's accuracy and performance, with a target type accuracy of at least 80% on a "
           "held-out test set.", label='Objective 3:', label_color=NAVY),
    dict(runs=[("All three objectives were achieved: ", S(28, NAVY, True)),
               ("the deployed model identified the type of 80.45% of held-out posts and analysed a journal in 59 "
                "to 74 ms.", S(28, BODY))], align='just', before=14),
]

TABLE_TITLE = 'Table 1: Results of the Deployed Model (Run 13)'
TABLE = [('Measure', 'Result'),
         ('Held-out test posts, type correct (2,394)', '80.45%'),
         ('Held-out macro-F1', '78.64%'),
         ('True type among the top two', '90.94%'),
         ('Validation posts, type correct (2,383)', '81.54%'),
         ('Unseen Reddit posts, type correct (17,688)', '75.05%'),
         ('Unseen suicidal posts opening a case (3,711)', '90.51%'),
         ('Journal analysis, 4 to 42 words', '59 to 74 ms'),
         ('With depression severity (Depression journals)', '123 to 170 ms'),
         ('Functional test suites passed', '22 of 22')]

METHOD = [
    bullet("Agile Scrum in short sprints, each ending with a working increment and a review.", before=0),
    bullet("Flask 3.1 web application: eleven modules, twenty-one MySQL tables, Flask-SocketIO for chat and video "
           "signaling."),
    bullet("Data: 20,074 training, 2,383 validation and 2,394 test posts from public labelled datasets (Sarkar; "
           "Low et al.; Patricia)."),
    bullet("Model: DistilBERT fine-tuned in TensorFlow to give the probability of nine types, Normal and eight "
           "issues, read in overlapping 256-token windows; an earlier run's model adds a depression severity, shown only."),
    bullet("Thirteen training runs; each later run was judged by a rule saved before training, on validation posts "
           "only, and the test set was scored once."),
    bullet("Triage rule: crisis wording opens a Severe case; a type's warning sign or Suicidal risk of 15% or "
           "more a Moderate one; questionnaires use their own bands. A counselor validates every case "
           "in Phase 2, after consulting the client by chat, video call or a completed session."),
]

VALID = [
    bullet("All 22 functional test suites passed, from sign-in and email verification to two-phase triage, "
           "encrypted storage, concurrent bookings and video calls.", before=0),
    bullet("A journal was analysed in 59 to 74 ms on a laptop CPU (target 150 ms), about 5.3 times faster than "
           "MentalBERT (123 to 170 ms with a depression severity)."),
    bullet("Security tests: journals, chat and notes were stored only as ciphertext, a changed byte failed the AES-GCM tag check, SQL "
           "injection and script payloads had no effect, and other users' requests were refused."),
    bullet("On 17,688 unseen Reddit posts the model read 75.05% correctly, and 90.51% of 3,711 unseen suicidal posts "
           "opened a case."),
    bullet("Future work: Malay text, labels from counselors' decisions, and a pilot in a university counselling "
           "service."),
]

SCOPE = [
    body("A web platform with three portals and eleven modules, built on Flask, MySQL and TensorFlow.",
         color=WHITE, before=0),
    bullet("Clients: PHQ-9, GAD-7 and DASS-21 check-ins, journals, booking, chat, video calls, progress, a resource "
           "library and helplines at any time.", color=WHITE, label='', before=10),
    bullet("Counselors: shared intake queue, client record with each journal's type probabilities (and depression severity), two-phase "
           "triage, safety plans, progress notes, and email alerts for new cases and sessions.", color=WHITE),
    bullet("Administrators: counselor accounts, suspensions, feedback reports, live system health and a log of "
           "every client record opened by staff.", color=WHITE),
    bullet("Security: AES-256-GCM per-field encryption, PBKDF2-SHA256 passwords, per-request account checks, WebRTC "
           "with DTLS-SRTP.", color=WHITE),
]
for p in SCOPE[1:]:
    p['runs'] = [r for r in p['runs'] if r[0].strip()]
for p in SCOPE:
    p['align'] = 'l'

REFS = [
    "1. Institute for Public Health (IKU). 2024. National Health and Morbidity Survey (NHMS) 2023: Non-Communicable "
    "Diseases and Healthcare Demand: Technical Report. Shah Alam: National Institutes of Health, Ministry of Health "
    "Malaysia.",
    "2. Sanh, V., Debut, L., Chaumond, J. and Wolf, T. 2019. DistilBERT, a distilled version of BERT: smaller, "
    "faster, cheaper and lighter. arXiv preprint arXiv:1910.01108.",
    "3. Kroenke, K., Spitzer, R.L. and Williams, J.B.W. 2001. The PHQ-9: validity of a brief depression severity "
    "measure. Journal of General Internal Medicine, 16(9), 606\u2013613.",
    "4. Hasan, K. and Saquer, J. 2025. A Benchmark Suite of Reddit-Derived Datasets for Mental Health Detection "
    "[Dataset]. Zenodo. https://doi.org/10.5281/zenodo.17114739",
]

FIGS = {  # file, caption
    1: ('fig1.png', "Figure 1: Client record: a journal's type probabilities"),
    2: ('fig2.png', 'Figure 2: Counselor triage queue, one card per case: Validate stays greyed out until a consultation'),
    3: ('fig3.png', 'Figure 3: Client dashboard: "Get help now" lists helplines at any time'),
    4: ('fig4.png', 'Figure 4: Two-phase triage'),
    5: ('fig5.png', 'Figure 5: Profiling engine and triage rule'),
}

# ---------------------------------------------------------------- build
def build(extra_left=0.0, extra_right=0.0):
    prs = Presentation(TEMPLATE)
    slide = prs.slides[0]
    KEEP = {2, 3, 6, 9, 10, 11, 12}          # header, orange bar, dark column, logos, title, names
    tree = slide.shapes._spTree
    for sh in list(slide.shapes):
        if sh.shape_id not in KEEP:
            tree.remove(sh._element)
    shapes = {sh.shape_id: sh for sh in slide.shapes}

    # title and names keep their boxes and letter spacing; only the text and font change
    write_paras(shapes[11].text_frame._txBody,
                [dict(runs=[(TITLE, S(65, WHITE, True, TITLE_FONT, spc=7.79))], align='ctr')])
    write_paras(shapes[12].text_frame._txBody,
                [dict(runs=[(t, S(36, WHITE, False, NAME_FONT, italic=True, spc=7.53))], align='l') for t in NAMES])

    from PIL import Image


    def picture(path, x, y, w, name, border=None):
        iw, ih = Image.open(path).size
        h = w * ih / iw
        pic = slide.shapes.add_picture(path, Cm(x), Cm(y), Cm(w), Cm(h))
        pic.name = name
        if border:
            ln = pic.line
            ln.color.rgb = __import__('pptx.dml.color', fromlist=['RGBColor']).RGBColor.from_string(border)
            ln.width = Pt(1.5)
        return h


    layout = []
    GAP_SECTION, GAP_HEAD = 1.5, 0.35

    # ---- left column
    LX, LW, BOTTOM = 2.5, 54.0, 117.4
    y = 26.6
    for title, paras in (('INTRODUCTION', INTRO), ('PROBLEM STATEMENT & OBJECTIVES', PROBLEM)):
        y += add_textbox(slide, 'H ' + title, LX, y, LW, heading(title)) + GAP_HEAD
        y += add_textbox(slide, 'B ' + title, LX, y, LW, paras) + GAP_SECTION + extra_left
        layout.append((title, round(y, 2)))

    # figure 1 (left) and table 1 (right), top-aligned
    top = y + 0.3
    FW = 24.0
    fh = picture(os.path.join(ASSETS, FIGS[1][0]), LX, top, FW, 'Figure 1', border='D9D2EC')
    fy = top + fh + 0.35
    fy += add_textbox(slide, 'Caption 1', LX, fy, FW, caption(FIGS[1][1]))
    TX = LX + FW + 1.5
    TW = LX + LW - TX
    ty = top + add_textbox(slide, 'Table title', TX, top, TW, caption(TABLE_TITLE, align='ctr')) + 0.35
    rows, cols = len(TABLE), 2
    row_h = 1.72
    tbl_shape = slide.shapes.add_table(rows, cols, Cm(TX), Cm(ty), Cm(TW), Cm(row_h * rows))
    tbl_shape.name = 'Table 1'
    tbl = tbl_shape.table
    tblPr = tbl._tbl.find(qn('a:tblPr'))
    tblPr.set('firstRow', '1')
    tblPr.set('bandRow', '0')
    sid = tblPr.find(qn('a:tableStyleId'))
    sid.text = '{5940675A-B579-460E-94D1-54222C63F5DA}'      # the template's "No Style, Table Grid"
    tbl.columns[0].width = Cm(TW - 7.2)
    tbl.columns[1].width = Cm(7.2)
    for r, row in enumerate(TABLE):
        tbl.rows[r].height = Cm(row_h)
        for c, val in enumerate(row):
            cell = tbl.cell(r, c)
            cell.margin_left = cell.margin_right = Cm(0.35)
            cell.margin_top = cell.margin_bottom = Cm(0.12)
            cell.vertical_anchor = 3   # middle
            body_el = cell.text_frame._txBody
            write_paras(body_el, [dict(runs=[(val, S(26, BLACK, r == 0 or c == 1 and r in (1,)))],
                                       align='ctr' if c == 1 or r == 0 else 'l')])
            tcPr = cell._tc.get_or_add_tcPr()
            if r == 0:
                fill = etree.SubElement(tcPr, qn('a:solidFill'))
                sc = etree.SubElement(fill, qn('a:schemeClr'), val='accent1')
                etree.SubElement(sc, qn('a:lumMod'), val='60000')
                etree.SubElement(sc, qn('a:lumOff'), val='40000')
            # measured check: label fits on one line
            if c == 0:
                need = text_width_pt(val, BODY_FONT, r == 0, 26) / 72 * 2.54
                if need > TW - 7.2 - 0.7:
                    print('WARNING table cell wraps:', val, round(need, 1))
    table_bottom = ty + row_h * rows
    y = max(fy, table_bottom) + GAP_SECTION + extra_left
    layout.append(('figure 1 / table 1', round(fy, 2), round(table_bottom, 2)))

    # methodology and validation side by side
    SW = (LW - 1.8) / 2
    ya = y + add_textbox(slide, 'H METHODOLOGY', LX, y, SW, heading('METHODOLOGY')) + GAP_HEAD
    ya += add_textbox(slide, 'B METHODOLOGY', LX, ya, SW, METHOD)
    xb = LX + SW + 1.8
    yb = y + add_textbox(slide, 'H SYSTEM VALIDATION', xb, y, SW, heading('SYSTEM VALIDATION')) + GAP_HEAD
    yb += add_textbox(slide, 'B SYSTEM VALIDATION', xb, yb, SW, VALID)
    y = max(ya, yb)
    layout.append(('method / validation', round(ya, 2), round(yb, 2)))

    # references at the bottom of the left column
    ref_paras = [dict(runs=[(t, S(24, BODY))], align='l', before=4) for t in REFS]
    rh = paras_height_cm(ref_paras, LW)
    hh = paras_height_cm(heading('MAIN REFERENCE', size=40), LW)
    ry = BOTTOM - rh - hh - GAP_HEAD
    add_textbox(slide, 'H MAIN REFERENCE', LX, ry, LW, heading('MAIN REFERENCE', size=40))
    add_textbox(slide, 'B MAIN REFERENCE', LX, ry + hh + GAP_HEAD, LW, ref_paras)
    layout.append(('left free space above references', round(ry - y, 2)))
    left_slack = ry - y - GAP_SECTION

    # ---- right (dark) column
    RX, RW, RBOTTOM = 59.6, 22.6, 116.4
    y = 27.2
    y += add_textbox(slide, 'H SYSTEM SCOPE & DESIGN', RX, y, RW,
                     heading('SYSTEM SCOPE & DESIGN', color=ORANGE, size=40)) + GAP_HEAD
    y += add_textbox(slide, 'B SYSTEM SCOPE & DESIGN', RX, y, RW, SCOPE) + 1.2 + extra_right
    for n in (2, 3, 4, 5):
        fh = picture(os.path.join(ASSETS, FIGS[n][0]), RX, y, RW, f'Figure {n}')
        y += fh + 0.3
        y += add_textbox(slide, f'Caption {n}', RX, y, RW, caption(FIGS[n][1], color=ORANGE)) + 1.0 + (extra_right if n < 5 else 0)
    layout.append(('right column bottom', round(y - 1.0, 2), 'limit', RBOTTOM))
    right_slack = RBOTTOM - (y - 1.0)

    for t in ('H SYSTEM SCOPE & DESIGN', 'H PROBLEM STATEMENT & OBJECTIVES'):
        pass
    heading_w = text_width_pt('PROBLEM STATEMENT & OBJECTIVES', HEAD_FONT, True, 44, 2.83) / 72 * 2.54
    scope_w = text_width_pt('SYSTEM SCOPE & DESIGN', HEAD_FONT, True, 40, 2.83) / 72 * 2.54
    print('heading widths cm', round(heading_w, 1), round(scope_w, 1), 'right col', RW)
    title_lines = para_lines(dict(runs=[(TITLE, S(65, WHITE, True, TITLE_FONT, spc=7.79))]), 77.5)
    print('title lines', title_lines)

    prs.core_properties.title = 'MindVision: AI-Assisted Psychological Risk Profiling System'
    prs.core_properties.author = 'Clement Tan Kai Hsueh'
    return prs, layout, left_slack, right_slack


_, _, ls, rs = build()
prs, layout, ls2, rs2 = build(max(ls, 0) / 3, max(rs, 0) / 4)
prs.save(OUT)
for row in layout:
    print(row)
print('slack before', round(ls, 2), round(rs, 2), 'after', round(ls2, 2), round(rs2, 2))
print('saved', OUT)
