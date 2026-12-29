"""Puts the rebuilt diagrams into FYP 2.docx: for each caption, the picture just before it gets the new PNG, and its
displayed height is set from the new image's proportions (width kept)."""
import os, re, struct, sys
sys.stdout.reconfigure(encoding='utf-8')
from docx import Document
from docx.oxml.ns import qn
DOC = r'D:\Project Development\MindVision\Documentation\FYP 2.docx'
DIA = r'D:\Project Development\MindVision\Documentation\diagrams'
if os.path.exists(r'D:\Project Development\MindVision\Documentation\~$FYP 2.docx'):
    sys.exit('report open in Word')
MAP = {'Figure 5.1:': 'fig5_1_crypto_engine.png', 'Figure 5.3:': 'fig5_2_api_safety_interceptor.png',
       'Figure 5.6:': 'fig5_3_two_phase_triage.png', 'Figure 5.8:': 'fig5_4_webrtc_telehealth.png',
       'Figure 5.10:': 'fig5_5_telemetry_monitoring.png', 'Figure 5.11:': 'fig5_6_dataset_pipeline.png',
       'Figure 5.12:': 'fig5_7_tokenization_tensor_pipeline.png',
       'Figure 5.13:': 'fig5_8_transformer_architecture.png', 'Figure 5.14:': 'fig5_9_inference_optimization.png',
       'Figure 5.15:': 'fig5_10_demographic_context_flow.png',
       'Figure 6.1:': 'fig6_1_critical_path_integration.png'}
doc = Document(DOC)
ps = doc.paragraphs
done = []
for i, p in enumerate(ps):
    st = p.style.name if p.style is not None else ''
    t = p.text.strip()
    key = next((k for k in MAP if t.startswith(k)), None)
    if st not in ('Figure', 'Caption') or not key:
        continue
    pic_p = next(ps[j] for j in range(i - 1, i - 4, -1) if ps[j]._p.findall('.//' + qn('a:blip')))
    drawing = pic_p._p.findall('.//' + qn('w:drawing'))
    assert len(drawing) == 1, f'{key}: {len(drawing)} drawings'
    blip = drawing[0].findall('.//' + qn('a:blip'))[0]
    part = doc.part.related_parts[blip.get(qn('r:embed'))]
    assert part.partname.endswith('.png'), part.partname
    new = open(os.path.join(DIA, MAP[key]), 'rb').read()
    w, h = struct.unpack('>II', new[16:24])
    part._blob = new
    ext = drawing[0].findall('.//' + qn('wp:extent'))[0]
    cx = int(ext.get('cx'))
    cy = int(round(cx * h / w))
    ext.set('cy', str(cy))
    for a_ext in drawing[0].findall('.//' + qn('a:ext')):
        if a_ext.get('cx') is not None:
            a_ext.set('cx', str(cx)); a_ext.set('cy', str(cy))
    done.append(f'{key} -> {MAP[key]} ({w}x{h}, {cx / 914400 * 2.54:.1f} x {cy / 914400 * 2.54:.1f} cm)')
assert len(done) == len(MAP), done
doc.save(DOC)
print('\n'.join(done))
