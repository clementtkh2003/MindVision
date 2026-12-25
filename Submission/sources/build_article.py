# -*- coding: utf-8 -*-
"""Fill the IEEE conference template with the MindVision article summary.
Usage: python -I build_article.py <template.docx> <out.docx> <diagrams_dir>"""
import copy, re, sys, os
import docx
from docx.shared import Cm, Emu
from docx.text.paragraph import Paragraph
from lxml import etree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import article_text as A

sys.stdout.reconfigure(encoding='utf-8')
tpl, out, diag = sys.argv[1:4]
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
NS = {
    'w': W,
    'wp': 'http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing',
    'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
    'wps': 'http://schemas.microsoft.com/office/word/2010/wordprocessingShape',
    'mc': 'http://schemas.openxmlformats.org/markup-compatibility/2006',
}
def q(tag):
    p, t = tag.split(':')
    return '{%s}%s' % (NS[p], t)

doc = docx.Document(tpl)
body = doc.element.body
els = list(body.iterchildren())

def text_of(el):
    return ''.join(t.text or '' for t in el.iter(q('w:t')))

# --- sanity: the template is the one inspected (element indices) ---
assert text_of(els[0]).startswith('Paper Title'), text_of(els[0])
assert text_of(els[1]).startswith('*Note'), text_of(els[1])
assert text_of(els[4]).startswith('line 1: 1st'), text_of(els[4])[:30]
assert text_of(els[10]).startswith('Abstract'), text_of(els[10])[:30]
assert text_of(els[85]).startswith('IEEE conference templates'), text_of(els[85])[:30]
assert els[86].find('.//' + q('w:txbxContent')) is not None
assert els[87].tag == q('w:sectPr')
sect_par = els[85]
tbl_tpl = copy.deepcopy(els[65])
assert tbl_tpl.tag == q('w:tbl')

# --- citations: number by first use ---
order = []
def cite(text):
    def rep(m):
        k = m.group(1)
        assert k in A.REFS, k
        if k not in order:
            order.append(k)
        return '[%d]' % (order.index(k) + 1)
    return re.sub(r'\{(\w+)\}', rep, text)

def clear_runs(p):
    for child in list(p):
        if child.tag != q('w:pPr'):
            p.remove(child)

def add_run(p_el, text, rpr_xml=''):
    r = etree.SubElement(p_el, q('w:r'))
    if rpr_xml:
        r.append(etree.fromstring('<w:rPr xmlns:w="%s">%s</w:rPr>' % (W, rpr_xml)))
    t = etree.SubElement(r, q('w:t'))
    t.text = text
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    return r

def add_break(p_el, kind=None, rpr_xml=''):
    r = etree.SubElement(p_el, q('w:r'))
    if rpr_xml:
        r.append(etree.fromstring('<w:rPr xmlns:w="%s">%s</w:rPr>' % (W, rpr_xml)))
    br = etree.SubElement(r, q('w:br'))
    if kind:
        br.set(q('w:type'), kind)

# --- title ---
clear_runs(els[0])
add_run(els[0], A.TITLE)
body.remove(els[1])  # "*Note: Sub-titles ..."

# --- authors: one paragraph, two columns ---
au = els[4]
clear_runs(au)
sp_el = au.find(q('w:pPr')).find(q('w:spacing'))
sp_el.set(q('w:before'), '0'); sp_el.set(q('w:beforeAutospacing'), '0')
SZ9 = '<w:sz w:val="18"/><w:szCs w:val="18"/>'
for i, (name, dept, org, city) in enumerate(A.AUTHORS):
    if i:
        add_break(au, 'column')
    add_run(au, name)  # Author style: 11 pt
    add_break(au, None, SZ9)
    add_run(au, dept, '<w:i/>' + SZ9)
    add_break(au, None, SZ9)
    add_run(au, org, '<w:i/>' + SZ9)
    add_break(au, None, SZ9)
    add_run(au, city, SZ9)
for i in (5, 6, 7):
    body.remove(els[i])
for i in (8, 9):
    cols = els[i].find('.//' + q('w:cols'))
    cols.set(q('w:num'), '2')

# --- remove the template body and the closing text box ---
for el in els[10:85]:
    body.remove(el)
body.remove(els[86])
# the closing paragraph keeps only its section break
ppr = sect_par.find(q('w:pPr'))
for child in list(ppr):
    if child.tag != q('w:sectPr'):
        ppr.remove(child)
clear_runs(sect_par)
SP = Paragraph(sect_par, doc._body)

def para(style, text=None):
    p = SP.insert_paragraph_before('', style=style)
    if text is not None:
        add_run(p._p, text)
    return p

def no_numbering(p):
    ppr = p._p.get_or_add_pPr()
    num = etree.SubElement(ppr, q('w:numPr'))
    etree.SubElement(num, q('w:ilvl')).set(q('w:val'), '0')
    etree.SubElement(num, q('w:numId')).set(q('w:val'), '0')
    # numPr must follow pStyle and keepNext/keepLines/pageBreakBefore/framePr/widowControl
    ppr.remove(num)
    pstyle = ppr.find(q('w:pStyle'))
    idx = list(ppr).index(pstyle) + 1 if pstyle is not None else 0
    ppr.insert(idx, num)

# --- abstract and keywords ---
p = para('Abstract')
add_run(p._p, 'Abstract', '<w:i/><w:iCs/>')
add_run(p._p, '—' + cite(A.ABSTRACT))
p = para('Keywords')
add_run(p._p, 'Keywords—' + A.KEYWORDS)

fig_no = 0
wide_figs = []
eq_no = 0
M = 'http://schemas.openxmlformats.org/officeDocument/2006/math'
def mr(t):
    return '<m:r><w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr><m:t>%s</m:t></m:r>' % t
def msub(base, sub):
    return '<m:sSub><m:e>%s</m:e><m:sub>%s</m:sub></m:sSub>' % (mr(base), mr(sub))
def msup(base_xml, sup_xml):
    return '<m:sSup><m:e>%s</m:e><m:sup>%s</m:sup></m:sSup>' % (base_xml, sup_xml)
EQS = {
    'softmax': (msub('p', 'k') + mr('=') +
                '<m:f><m:num>%s</m:num><m:den><m:nary><m:naryPr><m:chr m:val="\u2211"/><m:limLoc m:val="undOvr"/></m:naryPr>'
                '<m:sub>%s</m:sub><m:sup>%s</m:sup><m:e>%s</m:e></m:nary></m:den></m:f>'
                % (msup(mr('e'), msub('z', 'k')), mr('j=1'), mr('9'), msup(mr('e'), msub('z', 'j')))
                + mr(',\u2003k=1,\u2026,9')),
    'f2': (msub('F', '2') + mr('=') + '<m:f><m:num>%s</m:num><m:den>%s</m:den></m:f>' % (mr('5PR'), mr('4P+R'))),
}
def equation(omml, n):
    p = para('equation')
    ppr = p._p.get_or_add_pPr()
    tabs = etree.fromstring('<w:tabs xmlns:w="%s"><w:tab w:val="clear" w:pos="2520"/><w:tab w:val="clear" w:pos="5040"/>'
                            '<w:tab w:val="center" w:pos="2433"/><w:tab w:val="right" w:pos="4860"/></w:tabs>' % W)
    pstyle = ppr.find(q('w:pStyle'))
    pstyle.addnext(tabs)
    sp = etree.SubElement(ppr, q('w:spacing')); sp.set(q('w:before'), '120'); sp.set(q('w:after'), '120')
    TNR = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman"/>'
    r = etree.SubElement(p._p, q('w:r'))
    etree.SubElement(r, q('w:tab'))
    om = etree.fromstring('<m:oMath xmlns:m="%s" xmlns:w="%s">%s</m:oMath>' % (M, W, omml))
    p._p.append(om)
    r = etree.SubElement(p._p, q('w:r'))
    r.append(etree.fromstring('<w:rPr xmlns:w="%s">%s</w:rPr>' % (W, TNR)))
    etree.SubElement(r, q('w:tab'))
    t = etree.SubElement(r, q('w:t')); t.text = '(%d)' % n
tab_count = 0
last_p = None

def picture_paragraph(path, width_emu):
    """A centred paragraph holding one inline picture, created at the end of the body."""
    p = SP.insert_paragraph_before('', style='Normal')
    p.alignment = 1
    p.paragraph_format.space_before = Emu(0)
    p.paragraph_format.space_after = Emu(0)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(path, width=Emu(width_emu))
    return p

def caption_paragraph(text):
    p = SP.insert_paragraph_before('', style='figure caption')
    no_numbering(p)
    add_run(p._p, text)
    return p

TB_W = 10092 * 635  # full text width (two columns and the gap), EMU

def wide_figure(anchor_p, fname, cap, n, scale=0.96):
    path = os.path.join(diag, fname)
    from PIL import Image
    w, h = Image.open(path).size
    pic_w = int(TB_W * scale)   # share of the full text width (a payload's 4th item can set it)
    pic_h = int(pic_w * h / w)
    pic_p = picture_paragraph(path, pic_w)
    cap_p = caption_paragraph('Fig. %d. %s' % (n, cap))
    cap_p.paragraph_format.space_after = Emu(0)
    cy = pic_h + 330000
    xml = (
        '<w:r xmlns:w="{w}" xmlns:wp="{wp}" xmlns:a="{a}" xmlns:wps="{wps}" xmlns:mc="{mc}">'
        '<mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
        '<wp:anchor distT="0" distB="182880" distL="0" distR="0" simplePos="0" relativeHeight="{rh}" '
        'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="0">'
        '<wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="margin"><wp:align>center</wp:align></wp:positionH>'
        '<wp:positionV relativeFrom="margin"><wp:align>top</wp:align></wp:positionV>'
        '<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:wrapTopAndBottom/><wp:docPr id="{id}" name="Figure box {n}"/><wp:cNvGraphicFramePr/>'
        '<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">'
        '<wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>'
        '<wps:txbx><w:txbxContent/></wps:txbx>'
        '<wps:bodyPr rot="0" vert="horz" wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t" anchorCtr="0">'
        '<a:noAutofit/></wps:bodyPr></wps:wsp></a:graphicData></a:graphic></wp:anchor>'
        '</w:drawing></mc:Choice></mc:AlternateContent></w:r>'
    ).format(cx=TB_W, cy=cy, rh=251660000 + n, id=900 + n, n=n, **NS)
    run = etree.fromstring(xml)
    content = run.find('.//' + q('w:txbxContent'))
    for p in (pic_p, cap_p):
        p._p.getparent().remove(p._p)
        content.append(p._p)
    # anchor at the start of the paragraph that refers to the figure
    ppr = anchor_p._p.find(q('w:pPr'))
    pos = list(anchor_p._p).index(ppr) + 1 if ppr is not None else 0
    anchor_p._p.insert(pos, run)

def table(spec):
    global tab_count
    tab_count += 1
    th = para('table head', spec['title'])
    th.paragraph_format.keep_with_next = True
    t = etree.SubElement(body, q('w:tbl'))
    body.remove(t)
    t.append(copy.deepcopy(tbl_tpl.find(q('w:tblPr'))))
    grid = etree.SubElement(t, q('w:tblGrid'))
    for wv in spec['widths']:
        etree.SubElement(grid, q('w:gridCol')).set(q('w:w'), str(wv))
    for ri, row in enumerate([spec['header']] + spec['rows']):
        tr = etree.SubElement(t, q('w:tr'))
        if ri == 0:
            trpr = etree.SubElement(tr, q('w:trPr'))
            etree.SubElement(trpr, q('w:tblHeader'))
        last = ri == len(spec['rows'])
        for ci, (val, wv) in enumerate(zip(row, spec['widths'])):
            tc = etree.SubElement(tr, q('w:tc'))
            tcpr = etree.SubElement(tc, q('w:tcPr'))
            tw = etree.SubElement(tcpr, q('w:tcW'))
            tw.set(q('w:w'), str(wv)); tw.set(q('w:type'), 'dxa')
            etree.SubElement(tcpr, q('w:vAlign')).set(q('w:val'), 'center')
            p = etree.SubElement(tc, q('w:p'))
            pp = etree.SubElement(p, q('w:pPr'))
            etree.SubElement(pp, q('w:pStyle')).set(q('w:val'), 'tablecolhead' if ri == 0 else 'tablecopy')
            if ri < len(spec['rows']):
                etree.SubElement(pp, q('w:keepNext'))
            etree.SubElement(pp, q('w:jc')).set(q('w:val'), 'left' if ci == 0 else 'center')
            bold = '<w:b/>' if (ri > 0 and row[0] in ('Macro average',)) else ''
            add_run(p, val, bold)
    sect_par.addprevious(t)
    # a little space under the table
    sp = para('Normal')
    sp.paragraph_format.space_after = Emu(0)
    sp.paragraph_format.space_before = Emu(0)
    r = sp.add_run('')
    r.font.size = docx.shared.Pt(4)

for kind, payload in A.BODY:
    if kind == 'h1':
        para('Heading 1', payload).paragraph_format.keep_with_next = True
    elif kind == 'h2':
        para('Heading 2', payload).paragraph_format.keep_with_next = True
    elif kind == 'p':
        last_p = para('Body Text', cite(payload))
    elif kind == 'p0':
        last_p = para('Body Text', cite(payload))
        last_p.paragraph_format.first_line_indent = Emu(0)
    elif kind == 'eq':
        eq_no += 1
        equation(EQS[payload], eq_no)
    elif kind == 'table':
        table(payload)
    elif kind == 'fig_wide':
        fig_no += 1
        wide_figs.append((payload, fig_no))
    elif kind == 'fig_col':
        fig_no += 1
        picture_paragraph(os.path.join(diag, payload[0]), Cm(8.3))
        caption_paragraph('Fig. %d. %s' % (fig_no, cite(payload[1])))
    else:
        raise ValueError(kind)

para('Heading 5', 'Acknowledgment')
para('Body Text', A.ACK)
for payload, n in wide_figs:
    hits = [pp for pp in doc.paragraphs if pp.text.startswith(payload[2])]
    assert len(hits) == 1, payload[2]
    wide_figure(hits[0], payload[0], cite(payload[1]), n, *payload[3:4])
h = para('Heading 5', 'References')
h.paragraph_format.keep_with_next = True
for k in order:
    rp = para('references')
    for i, part in enumerate(A.REFS[k].split('*')):
        if part:
            add_run(rp._p, part, '<w:i/><w:iCs/>' if i % 2 else '')
    if 'http' in A.REFS[k]:
        rp.alignment = 0
unused = [k for k in A.REFS if k not in order]
assert not unused, unused

# figure references in the text must match the figures
alltext = ' '.join(cite(x[1]) for x in A.BODY if x[0] in ('p', 'p0'))
for n in range(1, fig_no + 1):
    assert 'Fig. %d' % n in alltext, n
assert 'Fig. %d' % (fig_no + 1) not in alltext
roman = ['I', 'II', 'III', 'IV', 'V', 'VI']
for n in range(tab_count):
    assert 'Table %s' % roman[n] in alltext, roman[n]

# empty the first-page footer (IEEE copyright placeholder)
for sec in doc.sections:
    for ft in (sec.first_page_footer, sec.footer):
        if not ft.is_linked_to_previous:
            for fp in ft.paragraphs:
                if 'IEEE' in fp.text or 'XXX' in fp.text:
                    clear_runs(fp._p)
doc.core_properties.title = A.TITLE
doc.core_properties.author = A.AUTHORS[0][0]
doc.core_properties.comments = ''
doc.save(out)
words = len(re.findall(r'\w+', ' '.join([A.ABSTRACT] + [x[1] for x in A.BODY if x[0] in ('p', 'p0')])))
print('saved', out, 'refs', len(order), 'figs', fig_no, 'tables', tab_count, 'words', words)
