import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pylib'))
import pymupdf
pdf, prefix, dpi = sys.argv[1], sys.argv[2], int(sys.argv[3])
d = pymupdf.open(pdf)
for i, p in enumerate(d):
    p.get_pixmap(dpi=dpi).save(f'{prefix}{i+1}.png')
print(len(d), 'pages')
