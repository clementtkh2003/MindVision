# -*- coding: utf-8 -*-
"""Types the candidate's details into Part A of the faculty's Final Thesis Submission Form (FYP/Thesis/001), which
has no form fields. Contact number, email, examiners, signatures and dates are left for the student and the
examiners to complete by hand. Needs PyMuPDF.
Usage: python -I fill_submission_form.py <FYP_Thesis Submission_001.pdf> <out.pdf>"""
import sys
import pymupdf

SRC, OUT = sys.argv[1:3]
X = 203.5                 # the value column starts at x = 199.9 pt
ROWS = {                  # label -> (top, bottom) of its table row, in points
    'Student Name': (209.2, 220.7),
    'Matric Number': (221.2, 232.7),
    'Project Title': (257.2, 268.7),
    'Supervisor': (269.2, 280.7),
}
VALUES = {
    'Student Name': 'CLEMENT TAN KAI HSUEH',
    'Matric Number': 'BI23110244',
    'Project Title': 'MINDVISION: AI-ASSISTED PSYCHOLOGICAL RISK PROFILING SYSTEM',
    'Supervisor': 'Profesor Madya Dr. NG GIAP WENG',
}
doc = pymupdf.open(SRC)
page = doc[0]
for label, (top, bottom) in ROWS.items():
    words = [w for w in page.get_text('words') if abs(w[1] - top) < 2 and w[0] < 150]
    assert words and label.startswith(words[0][4]), (label, words)
    page.insert_text((X, bottom - 2.6), VALUES[label], fontname='helv', fontsize=9)
# the "Name:" line under the student's signature
name_line = [w for w in page.get_text('words') if w[4] == 'Name:' and w[1] < 430]
assert len(name_line) == 1
x1, y1 = name_line[0][2], name_line[0][3]
page.insert_text((x1 + 6, y1 - 2.2), VALUES['Student Name'], fontname='helv', fontsize=10)
doc.save(OUT, garbage=3, deflate=True)
print('saved', OUT)
