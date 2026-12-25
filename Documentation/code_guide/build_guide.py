"""Builds Documentation/MindVision_Code_Guide.html, one page that explains the whole code.

    webapp\\venv\\Scripts\\python.exe Documentation\\code_guide\\build_guide.py

The facts (functions, addresses, access rules, tables, who uses what) are read from the code by extract.py. The explanations are
in notes/ (one block per file), sections/ (the text between), tables.txt and columns.txt. The script changes nothing in the
system. After building it lists what has no explanation yet and which explanations no longer match the code.

A block in notes/ starts with `@file <path>`. The lines after it:
  @module <number>, @title, @purpose     the head of the card
  @about                                 the text under it
  @group <heading>                       starts a group of functions
  @fn <name>, @const <NAME> / <NAME>     what a function or a fixed value is for (the text is on the next lines)
  @who <function> <text>                 who may use an address, when the code's role check does not say it exactly
  @calls <function> <route functions>    which routes a page function means, when its address has a changing part
  @usedby <function> <text>              a user of the function that the script cannot see in the code
"""
import argparse
import datetime
import json
import re
import sys
from html import escape
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

import extract  # noqa: E402
import figures  # noqa: E402

SECTIONS = [('overview', '01_overview', 'Overview'), ('structure', '02_structure', 'Folders and files'),
            ('connect', '03_connect', 'How the parts connect'), ('request', '04_request', 'How a request travels'),
            ('flows', '05_flows', 'What happens when…'), ('parts', '06_parts', 'Part by part'),
            ('routes', '07_routes', 'All addresses'), ('tables', '08_tables', 'The database'),
            ('settings', '09_settings', 'Settings and commands'), ('lookup', '10_lookup', 'Where to look'),
            ('noticed', '11_noticed', 'Weak points and leftovers'), ('about', '12_about', 'About this guide')]

W, M, B, T = 'webapp/', 'webapp/modules/', 'webapp/backend/', 'webapp/templates/'
MODULES = ['auth_module', 'assessment_module', 'ai_profiling_module', 'triage_module', 'progress_module', 'appointment_module',
           'chat_module', 'library_module', 'feedback_module', 'notification_module', 'system_incident_module']
SHORT = {'auth_module': 'Accounts', 'assessment_module': 'Assess.', 'ai_profiling_module': 'AI tools', 'triage_module': 'Triage',
         'progress_module': 'Progress', 'appointment_module': 'Sessions', 'chat_module': 'Chat', 'library_module': 'Library',
         'feedback_module': 'Feedback', 'notification_module': 'Notif.', 'system_incident_module': 'System',
         'common': 'common.py', 'alert_service': 'alert_service.py'}
GROUPS = [
    ('core', 'Start and shared code', 'The file that starts the system, and the toolbox that every route module uses.',
     [W + 'app.py', M + 'common.py', M + '__init__.py']),
    ('modules', 'The 11 route modules', 'Each one answers the browser for one subject.', [M + m + '.py' for m in MODULES]),
    ('services', 'Services', 'Encryption, email and alerts.', [B + 'crypto_service.py', B + 'mail_service.py', B + 'alert_service.py']),
    ('ai', 'The AI engine', 'These files read a journal and decide whether it opens a case.',
     [B + n for n in ('risk_analyzer.py', 'warning_wording.py', 'clinical_standards.py', 'background_context.py', 'text_cleaning.py')]),
    ('pages', 'The pages', 'Each page holds its own HTML and script. Shared parts come from `base.html`.', None),
    ('database', 'Database files', 'The design of the database, and the scripts that create, upgrade and refill it.',
     [W + 'schema.sql', W + 'init_db.py', W + 'migrate_db.py', W + 'backfill_profiles.py']),
    ('training', 'Training and checking the AI', 'Scripts that made the AI model and measured it. **The running system never uses them.** They are run by hand.', None),
    ('tests', 'The tests', 'Each script builds its own database, uses the system like a person would, and checks every answer.', None),
    ('documents', 'Report, poster and slide scripts', 'They draw figures and build the documents. They are not part of the system.', None)]
RUNTIME = [W + 'app.py', W + 'init_db.py', W + 'migrate_db.py', W + 'backfill_profiles.py', M + 'common.py', M + '__init__.py'] + \
          [M + m + '.py' for m in MODULES] + [B + n + '.py' for n in ('crypto_service', 'mail_service', 'alert_service', 'risk_analyzer',
                                              'warning_wording', 'clinical_standards', 'background_context', 'text_cleaning')]
CHECKS = ['check_client_access', 'check_assigned_counselor_access', 'check_consultation_access', 'check_appointment_access',
          '_is_own_client_record', '_get_authorized_triage']
# Method names that every file uses for something of its own: never guess which one is meant
GENERIC = {'commit', 'ping', 'rollback', 'cursor', 'close', 'read', 'default', 'get', '__init__'}
ROLE = {'client': 'client', 'counselor': 'counselor', 'admin': 'admin', 'any signed-in user': 'any signed-in user'}


# ---------------------------------------------------------------- notes

def parse_notes(folder):
    """{path: {'title', 'purpose', 'about', 'module', 'items': [(kind, names, text)]}} in the order of the note files."""
    files, cur, slot = {}, None, None
    for p in sorted(folder.glob('*.txt')):
        for raw in p.read_text(encoding='utf-8').split('\n'):
            m = re.match(r'@(file|module|title|purpose|about|group|fn|const|who|calls|usedby)\b ?(.*)$', raw)
            if not m:
                if slot is not None:
                    slot.append(raw)
                continue
            tag, rest = m.group(1), m.group(2).strip()
            if tag == 'file':
                cur = files.setdefault(rest, {'title': '', 'purpose': [], 'about': [], 'module': None, 'items': [], 'who': {}, 'calls': {}, 'usedby': {}, 'from': p.name})
                slot = None
            elif tag in ('title', 'module'):
                cur[tag] = rest
                slot = None
            elif tag in ('purpose', 'about'):
                slot = cur[tag]
                slot.append(rest)
            elif tag in ('who', 'calls', 'usedby'):
                name, text = rest.split(' ', 1)
                cur[tag][name] = text
                slot = None
            else:
                slot = []
                if tag == 'group':
                    cur['items'].append(('group', rest, slot))
                else:
                    cur['items'].append((tag, [n.strip() for n in rest.split(' / ')] if tag == 'const' else [rest], slot))
    for f in files.values():
        f['purpose'] = '\n'.join(f['purpose']).strip()
        f['about'] = '\n'.join(f['about']).strip()
        f['items'] = [(k, n, '\n'.join(t).strip()) for k, n, t in f['items']]
    return files


def parse_pairs(path):
    return [line.split('|') for line in path.read_text(encoding='utf-8').split('\n') if line.strip() and not line.startswith('#')]


# ---------------------------------------------------------------- the guide

class Guide:
    def __init__(self, root):
        self.root = root
        self.facts = extract.collect(root)
        self.py, self.pages, self.tables = self.facts['python'], self.facts['pages'], self.facts['tables']
        self.notes = parse_notes(HERE / 'notes')
        self.table_text = {t: (g, d) for t, g, d in parse_pairs(HERE / 'tables.txt')}
        self.column_text = {tuple(c.split('.')): d for c, d in parse_pairs(HERE / 'columns.txt')}
        self.problems, self.unlinked = [], {}
        self.index()
        self.connect()

    # ---- names and links

    def key(self, path):
        stem = Path(path).stem
        return {'__init__': 'modules-init'}.get(stem, stem)

    def fid(self, path):
        return 'file-' + self.key(path)

    def index(self):
        self.path_of = {}
        for path in list(self.notes) + list(self.py) + [p['path'] for p in self.pages.values()]:
            self.path_of.setdefault(Path(path).name, path)
        self.fns, self.consts = {}, {}
        for path, mod in self.py.items():
            self.fns[path] = {f['name']: f for f in mod['functions']}
            self.consts[path] = {c['name']: c for c in mod['constants']}
        for page in self.pages.values():
            self.fns[page['path']] = {f['name']: f for f in page['functions']}
            self.consts[page['path']] = {}
        self.runtime = [p for p in RUNTIME if p in self.py]
        self.page_paths = [p['path'] for p in self.pages.values()]
        self.scripts = [p for p in self.py if p not in self.runtime]
        self.routes = []
        for path in self.runtime:
            for f in self.py[path]['functions']:
                for r in f['routes']:
                    self.routes.append({'path': path, 'fn': f['name'], 'rule': r['rule'], 'methods': r['methods'], 'roles': f['roles'], 'f': f})
        self.column_home = {}
        for t, cols in self.tables.items():
            for c in cols:
                self.column_home.setdefault(c['name'], []).append(t)

    def fn_id(self, path, name):
        return 'fn-' + self.key(path) + '-' + name.replace('.', '-')

    def const_id(self, path, name):
        return 'const-' + self.key(path) + '-' + name

    def find_fn(self, path, name):
        """The function called `name` in this file: the full name, or the last part when only one function has it."""
        fns = self.fns.get(path, {})
        if name in fns:
            return name
        if name + '.__init__' in fns:
            return name + '.__init__'
        last = [n for n in fns if n.split('.')[-1] == name and name not in GENERIC]
        return last[0] if len(last) == 1 else None

    def link(self, name, here=None):
        """Address (#...) of the thing that `name` stands for, or None."""
        n = name.strip()
        n = n[:-2] if n.endswith('()') else n
        if n in self.path_of and self.path_of[n] in self.notes:
            return '#' + self.fid(self.path_of[n])
        if n.startswith('/'):
            r = self.match_route(n)
            return '#' + self.fn_id(r[0]['path'], r[0]['fn']) if r else None
        if here:
            f = self.find_fn(here, n)
            if f:
                return '#' + self.fn_id(here, f)
            if n in self.consts.get(here, {}) and self.noted_const(here, n):
                return '#' + self.const_id(here, n)
        if n in self.tables:
            return '#table-' + n
        if n in self.column_home and len(self.column_home[n]) == 1:
            return '#table-' + self.column_home[n][0]
        for group in (self.runtime, self.page_paths, self.scripts):
            hits = [(p, self.find_fn(p, n)) for p in group if self.find_fn(p, n)]
            if len(hits) > 1:
                base = [h for h in hits if h[0].endswith('/base.html')]
                hits = base or [h for h in hits if h[1] == n and '.' not in h[1]] if group is self.runtime else base or hits
            if len(hits) == 1:
                return '#' + self.fn_id(*hits[0])
            if len(hits) > 1:
                self.unlinked.setdefault('several: ' + n, set()).add(Path(here).name if here else 'sections')
                return None
            hits = [p for p in group if n in self.consts.get(p, {}) and self.noted_const(p, n)]
            if len(hits) == 1:
                return '#' + self.const_id(hits[0], n)
        return None

    def noted_const(self, path, name):
        return any(k == 'const' and name in names for k, names, _ in self.notes.get(path, {}).get('items', []))

    def match_route(self, url, meant=None):
        """Routes whose address fits `url`. Variable parts are ${...}, {{...}} or <...>."""
        u = re.sub(r'\$\{[^}]*\}|\{\{.*?\}\}|<[^>]*>', '*', url).split('?')[0].rstrip('/').split('/')
        exact, loose = [], []
        for r in self.routes:
            parts = re.sub(r'<[^>]*>', '*', r['rule']).rstrip('/').split('/')
            if len(parts) != len(u):
                continue
            if all(a == b or b == '*' for a, b in zip(u, parts)):
                exact.append((sum(a == b != '*' for a, b in zip(u, parts)), r))
            elif all(a == b or b == '*' or a == '*' for a, b in zip(u, parts)):
                loose.append(r)
        if exact:
            best = max(s for s, _ in exact)
            return [r for s, r in exact if s == best]
        return [r for r in loose if not meant or r['fn'] in meant]

    # ---- who uses what

    def module_path(self, module, here):
        """Project file behind an import, or None for a library."""
        tail = module.replace('.', '/') + '.py'
        for cand in (W + tail, str(Path(here).parent.as_posix()) + '/' + tail, B + tail):
            if cand in self.py:
                return cand
        return None

    def connect(self):
        self.uses = {}                      # file -> {file: [names]}
        names_from = {}                     # file -> {local name: (file, name or None for the whole file)}
        for path, mod in self.py.items():
            local, used = {}, {}
            body = re.sub(r'^\s*(?:from|import)\s[^\n(]*(?:\([^)]*\))?', '', mod['src'], flags=re.M)
            for imp in mod['imports']:
                if imp['names']:
                    target = self.module_path(imp['module'], path)
                    for name, alias in imp['names']:
                        whole = self.module_path(imp['module'] + '.' + name, path) if not target or imp['module'] in ('backend', 'modules') else None
                        if whole:
                            local[alias] = (whole, None)
                            used.setdefault(whole, [])
                        elif target:
                            local[alias] = (target, name)
                            used.setdefault(target, [])
                            if re.search(r'\b' + re.escape(alias) + r'\b', body) and name not in used[target]:
                                used[target].append(name)
                else:
                    target = self.module_path(imp['module'], path)
                    if target and target != path:
                        local[imp['as']] = (target, None)
                        used.setdefault(target, [])
            used.pop(path, None)
            self.uses[path], names_from[path] = used, local
        self.used_by = {}
        for path, used in self.uses.items():
            for target in used:
                self.used_by.setdefault(target, []).append(path)
        methods = {}
        for path in self.runtime:
            for name in self.fns[path]:
                if '.' in name and name.split('.')[0][0].isupper():
                    methods.setdefault(name.split('.')[-1], []).append((path, name))

        def resolve(path, parent, called):
            base, _, attr = called.rpartition('.')
            local = names_from.get(path, {})
            if not base and '.' not in called:
                scope = parent.split('.')
                while scope:                                    # a function defined inside this one, or beside it
                    cand = '.'.join(scope + [called])
                    if cand in self.fns[path] and cand != parent:
                        return path, cand
                    scope.pop()
                if called in self.fns[path]:
                    return path, called
                if called in local and local[called][1]:
                    target, name = local[called]
                    while name not in self.fns[target] and names_from.get(target, {}).get(name, (None, None))[1]:
                        target, name = names_from[target][name]     # passed on by the file it is imported from
                    if name in self.fns[target]:
                        return target, name
                    if name + '.__init__' in self.fns[target]:
                        return target, name + '.__init__'
                if called + '.__init__' in self.fns[path]:
                    return path, called + '.__init__'
                return None
            if base in local and local[base][1] is None:
                return (local[base][0], attr) if attr in self.fns[local[base][0]] else None
            own = [n for n in self.fns[path] if n.split('.')[-1] == attr and n.split('.')[0][0].isupper()]
            if len(own) == 1 and own[0] != parent and attr not in GENERIC - {'read'}:
                return path, own[0]
            hits = methods.get(attr, [])
            if len(hits) == 1 and attr not in GENERIC:
                return hits[0]
            return None

        self.calls, self.called_by, self.top_calls, self.alone = {}, {}, {}, set()

        def add(a, b):
            if a != b and b not in self.calls.setdefault(a, []):
                self.calls[a].append(b)
                self.called_by.setdefault(b, []).append(a)
        pages_of = {}                       # name of a page's route function -> where it is
        for r in self.routes:
            pages_of.setdefault(r['fn'], (r['path'], r['fn']))
        values = {}                         # functions read like a value (@property)
        for path in self.runtime:
            for f in self.py[path]['functions']:
                if f['property']:
                    values.setdefault(f['name'].split('.')[-1], []).append((path, f['name']))
        for path, mod in self.py.items():
            for f in mod['functions']:
                for called in f['calls']:
                    hit = resolve(path, f['name'], called)
                    if hit:
                        add((path, f['name']), hit)
                for attr in f['attributes']:
                    if len(values.get(attr, [])) == 1:
                        add((path, f['name']), values[attr][0])
                for name in f['sends_to']:
                    if name in pages_of:
                        add((path, f['name']), pages_of[name])
                for guard in f['guards']:
                    hit = resolve(path, '', guard)
                    if hit:
                        self.called_by.setdefault(hit, []).append((path, f['name']))
            for called in mod['calls'] + mod['calls_alone']:
                hit = resolve(path, '', called)
                if hit:
                    self.top_calls.setdefault(hit, [])
                    if path not in self.top_calls[hit]:
                        self.top_calls[hit].append(path)
                    if hit[0] == path and called not in mod['calls']:
                        self.alone.add(hit)
        # Pages: functions of the same page and of base.html, and the addresses they ask for
        base = self.pages.get('base.html')
        base_names = {f['name'] for f in base['functions']} if base else set()
        self.from_markup, self.from_page, self.from_script, self.linked = set(), {}, set(), {}
        self.page_routes = {}
        # An address whose middle part changes fits several routes: `@calls` in the notes names the ones that are meant
        meant = {(p, fn): names.split() for p, note in self.notes.items() for fn, names in note['calls'].items()}
        for page in self.pages.values():
            path = page['path']
            own = {f['name'] for f in page['functions']}
            shared = base_names if page['extends'] == 'base.html' else set()
            for f in page['functions']:
                body = f['body']
                for g in page['functions']:
                    if g is not f and f['line'] <= g['line'] and g['end'] <= f['end']:
                        body = body.replace(g['body'], '')
                for name in dict.fromkeys(re.findall(r'\b([A-Za-z_]\w*)\b(?=\s*[(),;])', body)):
                    scope = f['name'].split('.')
                    while scope and '.'.join(scope + [name]) not in own:      # a function inside this one, or beside it
                        scope.pop()
                    full = '.'.join(scope + [name])
                    if full in own:
                        if full != f['name']:
                            add((path, f['name']), (path, full))
                    elif name in shared and name not in own:
                        add((path, f['name']), (base['path'], name))
                for url in f['urls']:
                    for r in self.match_route(url, meant.get((path, f['name']))):
                        add((path, f['name']), (r['path'], r['fn']))
            markup = re.findall(r'(?<![\w-])on[a-z]+\s*=\s*"([^"]*)"', page['src'])
            rest = '\n'.join(re.findall(r'<script>(.*?)</script>', page['src'], re.S))      # script outside the named functions
            for f in sorted(page['functions'], key=lambda f: -len(f['body'])):
                rest = rest.replace(f['body'], '')
            rest = re.sub(r'(?<!:)//[^\n]*', '', rest)
            for name in own | shared:
                full, short = (path if name in own else base['path'], name), name.split('.')[-1]
                if any(re.search(r'(?<![\w.])' + re.escape(short) + r'\(', m) for m in markup):
                    self.from_markup.add(full)
                if '.' not in name and re.search(r'(?<![\w.])' + re.escape(short) + r'\b(?=\s*[(),;])', rest):
                    self.from_script.add(full)
            for link in page['links']:
                pattern = re.compile(re.sub(r'\\\{\\\{.*?\\\}\\\}|\\\$\\\{.*?\\\}', '[^/]+', re.escape(link)))
                for r in self.routes:
                    if 'GET' in r['methods'] and not r['rule'].startswith('/api/') and pattern.fullmatch(re.sub(r'<[^>]+>', '1', r['rule'])):
                        users = self.linked.setdefault((r['path'], r['fn']), [])
                        if path not in users:
                            users.append(path)
            hits = {}
            for u in page['urls']:
                around = [f['name'] for f in page['functions'] if f['line'] <= u['line'] <= f['end']]
                rs = self.match_route(u['url'], next((meant[path, n] for n in reversed(around) if (path, n) in meant), None))
                if not rs:
                    self.problems.append(f"{page['path']}:{u['line']}: no route fits {u['url']}")
                for r in rs:
                    hits.setdefault(r['path'], [])
                    if r['fn'] not in hits[r['path']]:
                        hits[r['path']].append(r['fn'])
                    if not any(f['line'] <= u['line'] <= f['end'] for f in page['functions']):
                        users = self.from_page.setdefault((r['path'], r['fn']), [])
                        if path not in users:
                            users.append(path)
            self.page_routes[path] = hits
        self.opened_by = {}
        for path in self.runtime:
            for f in self.py[path]['functions']:
                for name in f['pages']:
                    if name in self.pages:
                        self.opened_by.setdefault(self.pages[name]['path'], []).append((path, f['name']))

    # ---- text

    INLINE = re.compile(r'`([^`]+)`|\*\*(.+?)\*\*|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*])|\[([^\]]+)\]\(([^)]+)\)')

    def inline(self, text, here=None):
        out, pos = [], 0
        for m in self.INLINE.finditer(text):
            out.append(escape(text[pos:m.start()], quote=False))
            code, bold, ital, label, href = m.groups()
            if code is not None:
                out.append(self.code(code, here))
            elif bold is not None:
                out.append('<strong>' + self.inline(bold, here) + '</strong>')
            elif ital is not None:
                out.append('<em>' + self.inline(ital, here) + '</em>')
            else:
                out.append(f'<a href="{escape(href)}">{self.inline(label, here)}</a>')
            pos = m.end()
        out.append(escape(text[pos:], quote=False))
        return ''.join(out)

    def code(self, name, here=None):
        href = self.link(name, here)
        shown = f'<code>{escape(name, quote=False)}</code>'
        if href:
            return f'<a class="c" href="{href}">{shown}</a>'
        self.unlinked.setdefault(name, set()).add(Path(here).name if here else 'sections')
        return shown

    def md(self, text, here=None, slot=None, level=3):
        """The small text format of the notes: paragraphs, lists, tables, ### headings, {{...}} for generated parts."""
        out, lines, i = [], text.split('\n'), 0
        starts = re.compile(r'(- |\d+\. |\||### |\{\{[a-z]+(:\w+)?\}\}\s*$)')
        while i < len(lines):
            line = lines[i].rstrip()
            if not line:
                i += 1
            elif re.fullmatch(r'\{\{[a-z]+(:\w+)?\}\}', line):
                out.append(slot(line[2:-2]) if slot else '')
                i += 1
            elif line.startswith('### '):
                title = line[4:]
                hid = slot('heading:' + title) if slot else None
                out.append(f'<h{level}' + (f' id="{hid}"' if hid else '') + f'>{self.inline(title, here)}</h{level}>')
                i += 1
            elif line.startswith('- ') or re.match(r'\d+\. ', line):
                tag = 'ul' if line.startswith('- ') else 'ol'
                pat = r'- ' if tag == 'ul' else r'\d+\. '
                items = []
                while i < len(lines) and re.match(pat, lines[i]):
                    items.append(re.sub('^' + pat, '', lines[i].rstrip()))
                    i += 1
                out.append(f'<{tag}>' + ''.join(f'<li>{self.inline(t, here)}</li>' for t in items) + f'</{tag}>')
            elif line.startswith('|'):
                rows = []
                while i < len(lines) and lines[i].startswith('|'):
                    rows.append([c.strip() for c in re.split(r'(?<!\\)\|', lines[i].strip().strip('|'))])
                    i += 1
                head, body = rows[0], [r for r in rows[1:] if not all(re.fullmatch(r':?-+:?', c) for c in r)]
                out.append('<div class="tw"><table><thead><tr>' + ''.join(f'<th scope="col">{self.inline(c, here)}</th>' for c in head)
                           + '</tr></thead><tbody>' + ''.join(self.row_tag(slot, r[0]) + ''.join(f'<td>{self.inline(c, here)}</td>' for c in r) + '</tr>' for r in body)
                           + '</tbody></table></div>')
            else:
                para = [line]
                i += 1
                while i < len(lines) and lines[i].strip() and not starts.match(lines[i]):
                    para.append(lines[i].strip())
                    i += 1
                out.append('<p>' + self.inline(' '.join(para), here) + '</p>')
        return '\n'.join(out)

    @staticmethod
    def row_tag(slot, first):
        rid = slot('row:' + first) if slot else None
        return f'<tr id="{rid}">' if rid else '<tr>'

    def first_sentence(self, text):
        t = re.sub(r'\n.*', '', text.strip(), flags=re.S)
        m = re.match(r'(.+?[.!?])(?=\s+[A-Z`*"]|$)', t)
        s = m.group(1) if m else t
        return s + '**' if s.count('**') % 2 else s

    def file_link(self, path):
        name = Path(path).name
        if path in self.notes:
            return f'<a class="c" href="#{self.fid(path)}"><code>{escape(name)}</code></a>'
        return f'<code>{escape(name)}</code>'

    def fn_link(self, path, name, label=None):
        return f'<a class="c" href="#{self.fn_id(path, name)}"><code>{escape(label or name)}</code></a>'

    def table_link(self, t):
        return f'<a class="c" href="#table-{t}"><code>{t}</code></a>'

    def edit_link(self, path, line):
        where = (self.root / path).as_posix().replace(' ', '%20')
        return f'vscode://file/{where}:{line}'

    # ---- file cards

    def who(self, path, f):
        note = self.notes.get(path, {}).get('who', {}).get(f['name'])
        if note:
            return note
        if f['roles']:
            return ' or '.join(ROLE[r] for r in f['roles'])
        return 'anyone'

    def meta(self, path, f):
        """One line under a function's name: its address, who may use it, and the access checks inside."""
        bits = []
        for r in f.get('routes') or []:
            bits.append(f'<span class="rt"><b>{", ".join(r["methods"])}</b> <code>{escape(r["rule"])}</code></span>')
        if f.get('event'):
            bits.append(f'<span class="rt"><b>LIVE</b> <code>{escape(f["event"])}</code></span>')
        if f.get('routes'):
            bits.append('<span>For: ' + escape(self.who(path, f)) + '</span>')
        checks = [c for c in CHECKS if c in f.get('calls', [])] if (f.get('routes') or f.get('event')) else []
        if checks:
            bits.append('<span>Checks: ' + ', '.join(self.code(c, path) for c in checks) + '</span>')
        return '<div class="fm">' + ''.join(bits) + '</div>' if bits else ''

    def fn_row(self, path, name, text):
        f = self.fns[path][name]
        n = self.fn_no[(path, name)]
        shown = name if not name.endswith('.__init__') else name.rsplit('.', 1)[0] + ' (start)'
        what = self.md(text, path) if text else '<p class="miss">No explanation yet.</p>'
        return (f'<div class="fn" id="{self.fn_id(path, name)}"><div class="fh"><h5><code>{escape(shown)}</code></h5>'
                f'<button class="cb" type="button" data-n="{n}" aria-expanded="false">Show code</button></div>'
                + self.meta(path, f) + f'<div class="d">{what}</div></div>')

    def facts_list(self, path):
        rows = []
        page = self.pages.get(Path(path).name) if path in self.page_paths else None

        def row(label, html):
            if html:
                rows.append(f'<div><dt>{label}</dt><dd>{html}</dd></div>')
        if page:
            opened = self.opened_by.get(path, [])
            row('Opened by', ', '.join(self.fn_link(p, n) + ' in ' + self.file_link(p) for p, n in opened))
            children = [p['path'] for p in self.pages.values() if p['extends'] == Path(path).name]
            if children:
                row('Frame of', ', '.join(self.file_link(c) for c in children))
            elif page['extends']:
                row('Sits in', self.file_link(T + page['extends']))
            row('Asks the server', '<br>'.join(self.file_link(p) + ': ' + ', '.join(self.fn_link(p, n) for n in names)
                                               for p, names in self.page_routes[path].items()))
            row('Live events', ', '.join(f'<code>{e}</code>' for e in sorted(set(page['emits'] + page['listens']))))
        elif path in self.py:
            mod = self.py[path]

            def names(target, ns):
                shown = [n for n in ns]
                return (' (' + ', '.join(self.code(n, target) for n in shown) + ')') if shown else ''
            row('Uses', '<br>'.join(self.file_link(t) + names(t, ns) for t, ns in self.uses[path].items()))
            users = [u for u in self.used_by.get(path, []) if u in self.runtime] if path in self.runtime else self.used_by.get(path, [])
            others = len(self.used_by.get(path, [])) - len(users)
            row('Used by', ', '.join(self.file_link(u) for u in users)
                + (f'{", and " if users else ""}{others} scripts that train or check the AI, or test the system' if others > 1 else
                   f'{", and " if users else ""}one more script' if others == 1 else ''))
            if path in self.runtime:
                tabs = mod['tables']
                row('Reads', ', '.join(self.table_link(t) for t in self.tables if 'read' in tabs.get(t, [])))
                row('Writes', ', '.join(self.table_link(t) for t in self.tables if set(tabs.get(t, [])) & {'insert', 'update', 'delete'}))
            opened = list(dict.fromkeys(n for f in mod['functions'] for n in f['pages'] if n in self.pages))
            row('Opens pages', ', '.join(self.file_link(self.pages[n]['path']) for n in opened))
            asks = [p for p in self.page_paths if path in self.page_routes[p]]
            row('Pages that ask it', ', '.join(self.file_link(p) for p in asks))
        return '<dl class="facts">' + ''.join(rows) + '</dl>' if rows else ''

    def figure(self, name, here=None):
        self.used_figs.add(name)
        svg, caption = self.figs[name]
        return f'<figure class="fig"><div class="fw">{svg}</div><figcaption>{self.inline(caption, here)}</figcaption></figure>'

    def note_slot(self, name):
        kind, _, arg = name.partition(':')
        return self.figure(arg) if kind == 'fig' else None if kind == 'heading' else ''

    def card(self, path):
        note = self.notes[path]
        name = Path(path).name
        src = self.source(path)
        lines = len(src.splitlines())
        title = note['title']
        if note['module']:
            title = f"{note['module']}. {title}"
        head = (f'<span class="ft">{escape(title)}</span> <code class="fp">{escape(name)}</code>' if title else f'<code class="ft">{escape(name)}</code>')
        body = [self.md(note['about'], path, self.note_slot) if note['about'] else '', self.facts_list(path)]
        listed, group_open = set(), False
        for kind, names, text in note['items']:
            if kind == 'group':
                body.append(f'<h4>{self.inline(names, path)}</h4>')
                if text:
                    body.append(self.md(text, path))
                group_open = True
            elif kind == 'const':
                known = [n for n in names if n in self.consts.get(path, {})]
                for n in names:
                    if n not in known and path in self.py:
                        self.problems.append(f'{note["from"]}: constant {n} is not in {path}')
                ids = ''.join(f'<span id="{self.const_id(path, n)}"></span>' for n in known[1:])
                button = ''
                if known:
                    a, b = self.consts[path][known[0]], self.consts[path][known[-1]]
                    button = f'<button class="cb" type="button" data-c="{self.file_no[path]},{a["line"]},{max(a["end"], b["end"])}" aria-expanded="false">Show code</button>'
                body.append(f'<div class="fn" id="{self.const_id(path, names[0])}">{ids}<div class="fh"><h5>'
                            + ' '.join(f'<code>{escape(n)}</code>' for n in names) + f'</h5>{button}</div><div class="d">{self.md(text, path)}</div></div>')
            else:
                full = self.find_fn(path, names[0]) or self.find_fn(path, names[0].split('.')[-1])
                if not full:
                    self.problems.append(f'{note["from"]}: function {names[0]} is not in {path}')
                    continue
                listed.add(full)
                body.append(self.fn_row(path, full, text))
        missing = [n for n in self.fns.get(path, {}) if n not in listed]
        if missing:
            group = 'runtime' if path in self.runtime else 'page' if path in self.page_paths else 'script'
            self.missing.setdefault(group, []).append((path, missing))
            if group != 'script':
                body.append('<h4>Without an explanation</h4>' + ''.join(self.fn_row(path, n, '') for n in missing))
            else:
                body.append('<p class="rest">Also in this file: ' + ', '.join(f'<code id="{self.fn_id(path, n)}">{escape(n)}</code>' for n in missing) + '.</p>')
        if src:
            body.append(f'<p class="whole"><button class="cb" type="button" data-w="{self.file_no[path]}" aria-expanded="false">Show the whole file</button> '
                        f'<a href="{self.edit_link(path, 1)}">Open in VS Code</a></p>')
        return (f'<details class="file" id="{self.fid(path)}"><summary><span class="fl">{head}<span class="fs">{self.inline(note["purpose"], path)}</span></span>'
                f'<span class="fn-lines">{lines:,} lines</span></summary><div class="fb">{"".join(body)}</div></details>')

    def source(self, path):
        if path in self.py:
            return self.py[path]['src']
        if Path(path).name in self.pages and path.startswith(T):
            return self.pages[Path(path).name]['src']
        if path.endswith('schema.sql'):
            return self.facts['schema']
        if path.endswith('style.css'):
            return self.facts['style']
        return ''

    # ---- generated parts

    def matrix_shared(self):
        cols = [('Encryption', {'encrypt_text', 'decrypt_text', 'migrate_legacy_plaintext_records'}), ('AI engine', {'analyze_journal', 'perform_live_system_probe'}),
                ('Case timeline', {'log_triage_event'}), ('Access log', {'log_record_access'}), ('Case alerts', {'alert_case'}),
                ('Notifications', {'notify'}), ('Emails with a code', {'send_email'}), ('Live connection', {'emit'})]
        out = []
        for m in MODULES:
            mod = self.py[M + m + '.py']
            called = {c.split('.')[-1] for f in mod['functions'] for c in f['calls']}
            for must in ('get_db',):
                if must not in called:
                    self.problems.append(f'{m} does not use {must}, but the text says every module does')
            if not any(f['roles'] or set(f['calls']) & set(CHECKS) for f in mod['functions']):
                self.problems.append(f'{m} has no sign-in check, but the text says every module does')
            cells = []
            for label, names in cols:
                hit = bool(called & names) or (label == 'Notifications' and 'insert' in mod['tables'].get('Notification', []))
                cells.append(f'<td class="mk">{"<span class=dot role=img aria-label=yes></span>" if hit else ""}</td>')
            title = self.notes[M + m + '.py']['title']
            out.append(f'<tr><th scope="row"><a href="#{self.fid(M + m + ".py")}">{escape(title)}</a></th>{"".join(cells)}</tr>')
        return ('<div class="tw"><table class="mx"><thead><tr><th scope="col">Module</th>' + ''.join(f'<th scope="col">{c}</th>' for c, _ in cols)
                + '</tr></thead><tbody>' + ''.join(out) + '</tbody></table></div>'
                '<p class="note">All 11 also use the database connection and the sign-in checks of ' + self.file_link(M + 'common.py')
                + '. A case alert is a notification and an email in one.</p>')

    def matrix_tables(self):
        cols = [M + m + '.py' for m in MODULES] + [M + 'common.py', B + 'alert_service.py']
        rows, group = [], None
        for t, (g, _) in self.table_text.items():
            if g != group:
                rows.append(f'<tr class="gr"><th scope="rowgroup" colspan="{len(cols) + 1}">{escape(g)}</th></tr>')
                group = g
            cells = []
            for c in cols:
                k = set(self.py[c]['tables'].get(t, []))
                r, w = 'read' in k, bool(k & {'insert', 'update', 'delete'})
                cells.append('<td class="mk">' + (f'<abbr title="{"reads and writes" if r and w else "reads" if r else "writes"}">{"R" if r else ""}{"W" if w else ""}</abbr>' if k else '') + '</td>')
            rows.append(f'<tr><th scope="row">{self.table_link(t)}</th>{"".join(cells)}</tr>')
        heads = ''.join(f'<th scope="col"><a href="#{self.fid(c)}">{SHORT[self.key(c)]}</a></th>' for c in cols)
        return (f'<div class="tw"><table class="mx small"><thead><tr><th scope="col">Table</th>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
                '<p class="note">R means the file reads the table. W means it adds, changes or deletes rows. The one-time job that encrypts old text ('
                + self.code('migrate_legacy_plaintext_records') + ') is not shown.</p>')

    def matrix_pages(self):
        rows = []
        for path in [p for p in self.notes if p in self.page_paths]:
            opened = self.opened_by.get(path, [])
            if not opened:
                continue
            addresses, who = [], []
            for p, n in opened:
                f = self.fns[p][n]
                for r in f['routes']:
                    if f"<code>{escape(r['rule'])}</code>" not in addresses:
                        addresses.append(f"<code>{escape(r['rule'])}</code>")
                if self.who(p, f) not in who:
                    who.append(self.who(p, f))
            mods = [self.file_link(p) for p in self.page_routes[path]]
            if Path(path).name == 'error.html':                # also shown by app.py for every address that does not exist
                addresses, who = ['any address that does not exist or fails'], ['anyone']
            asks = ', '.join(mods)
            if self.pages[Path(path).name]['emits']:
                asks = asks + ' and the live connection' if mods else 'only the live connection'
            rows.append(f'<tr><td><a href="#{self.fid(path)}">{escape(self.notes[path]["title"] or Path(path).name)}</a></td><td>{"<br>".join(addresses)}</td>'
                        f'<td>{escape(" / ".join(who))}</td><td>{asks or "nothing, the server fills it in"}</td></tr>')
        return ('<div class="tw"><table><thead><tr><th scope="col">Page</th><th scope="col">Address</th><th scope="col">For</th>'
                '<th scope="col">Asks these modules for data</th></tr></thead><tbody>' + ''.join(rows) + '</tbody></table></div>'
                '<p class="note">Every signed-in page also uses ' + self.file_link(T + 'base.html') + ', which loads the notifications.</p>')

    def tree(self):
        rows = [r for r in (HERE / 'sections' / 'tree.txt').read_text(encoding='utf-8').split('\n') if r.strip()]
        items, stack = [], []
        for r in rows:
            depth = (len(r) - len(r.lstrip(' '))) // 2
            name, _, text = r.strip().partition(' | ')
            items.append((depth, name, text))

        def build(i, depth, prefix):
            out = []
            while i < len(items) and items[i][0] == depth:
                _, name, text = items[i]
                path = prefix + name
                label = f'<code>{escape(name)}</code>'
                if path in self.notes:
                    label = f'<a class="c" href="#{self.fid(path)}">{label}</a>'
                elif not name.endswith('/') and '.' in name and '…' not in name and not (self.root / path).exists():
                    self.problems.append(f'tree.txt: {path} does not exist')
                elif name.endswith('/') and not (self.root / path).exists():
                    self.problems.append(f'tree.txt: folder {path} does not exist')
                i += 1
                kids = ''
                if i < len(items) and items[i][0] > depth:
                    kids, i = build(i, depth + 1, path)
                out.append(f'<li class="{"dir" if name.endswith("/") else "leaf"}" style="--d:{depth}"><div>{label}<span>{self.inline(self.numbers(text))}</span></div>{kids}</li>')
            return '<ul>' + ''.join(out) + '</ul>', i
        return '<div class="tree">' + build(0, 0, '')[0] + '</div>'

    def numbers(self, text):
        backend = [p for p in self.py if p.startswith(B)]
        n = {'pages': len([p for p in self.pages if not p.startswith('_') and p not in ('base.html', 'public_base.html')]), 'templates': len(self.pages),
             'tests': len([p for p in self.py if p.startswith('webapp/tests/')]), 'tables': len(self.tables), 'routes': len(self.routes),
             'scripts': len([p for p in backend if p not in self.runtime]), 'date': self.date}
        return re.sub(r'\{\{n:(\w+)\}\}', lambda m: str(n[m.group(1)]), text).replace('{{date}}', self.date)

    def routes_part(self):
        out = []
        for path in self.runtime:
            rs = [r for r in self.routes if r['path'] == path]
            if not rs:
                continue
            title = self.notes[path]['title'] or Path(path).name
            hid = 'routes-' + self.key(path)
            self.sub['routes'].append((hid, title))
            texts = {n[0]: t for k, n, t in self.notes[path]['items'] if k == 'fn'}
            body = []
            for r in rs:
                checks = [c for c in CHECKS if c in r['f']['calls']]
                body.append(f'<tr><td class="me">{", ".join(r["methods"])}</td><td><code class="ad">{escape(r["rule"]).replace("/", "/<wbr>")}</code></td>'
                            f'<td>{self.inline(self.first_sentence(texts.get(r["fn"], "")), path)} {self.fn_link(path, r["fn"])}</td>'
                            f'<td>{escape(self.who(path, r["f"]))}</td><td>{", ".join(self.code(c, path) for c in checks)}</td></tr>')
            out.append(f'<h3 id="{hid}">{escape(title)}</h3><div class="tw"><table class="rts"><thead><tr><th scope="col">Method</th><th scope="col">Address</th>'
                       f'<th scope="col">What it does</th><th scope="col">Who</th><th scope="col">Also checked</th></tr></thead><tbody>{"".join(body)}</tbody></table></div>')
        return ''.join(out)

    def tables_part(self):
        out, group = [], None
        users = [M + m + '.py' for m in MODULES] + [M + 'common.py', B + 'alert_service.py']
        for t, (g, text) in self.table_text.items():
            if g != group:
                hid = 'tables-' + re.sub(r'\W+', '-', g.lower())
                self.sub['tables'].append((hid, g))
                out.append(f'<h3 id="{hid}">{escape(g)}</h3>')
                group = g
            cols = []
            for c in self.tables[t]:
                what = self.column_text.get((t, c['name']))
                if not what:
                    self.problems.append(f'columns.txt: {t}.{c["name"]} has no explanation')
                marks = ('<span class="tag">key</span>' if c['key'] else '') + (f' <span class="tag">links to {self.table_link(c["link"])}</span>' if c['link'] else '')
                cols.append(f'<tr><td><code>{c["name"]}</code></td><td>{self.inline(what or "")} {marks}</td><td class="ty">{escape(c["type"].lower())}</td></tr>')
            readers = [u for u in users if 'read' in self.py[u]['tables'].get(t, [])]
            writers = [u for u in users if set(self.py[u]['tables'].get(t, [])) & {'insert', 'update', 'delete'}]
            out.append(f'<details class="file tb" id="table-{t}"><summary><span class="fl"><code class="ft">{t}</code><span class="fs">{self.inline(text)}</span></span>'
                       f'<span class="fn-lines">{len(self.tables[t])} columns</span></summary><div class="fb"><dl class="facts">'
                       f'<div><dt>Read by</dt><dd>{", ".join(self.file_link(u) for u in readers) or "nothing"}</dd></div>'
                       f'<div><dt>Written by</dt><dd>{", ".join(self.file_link(u) for u in writers) or "only the script that creates the demo data"}</dd></div></dl>'
                       f'<div class="tw"><table class="cols"><thead><tr><th scope="col">Column</th><th scope="col">What it holds</th><th scope="col">Type</th></tr></thead>'
                       f'<tbody>{"".join(cols)}</tbody></table></div></div></details>')
        for t in self.tables:
            if t not in self.table_text:
                self.problems.append(f'tables.txt: {t} has no explanation')
        for t, c in self.column_text:
            if t not in self.tables or c not in {x['name'] for x in self.tables[t]}:
                self.problems.append(f'columns.txt: {t}.{c} is not in schema.sql')
        return ''.join(out)

    def parts_part(self):
        out, done = [], set()
        for gid, title, intro, paths in GROUPS:
            if paths is None:
                paths = [p for p in self.notes if p not in done and (
                    gid == 'pages' and (p.startswith(T) or p.endswith('style.css')) or gid == 'training' and p.startswith(B)
                    or gid == 'tests' and p.startswith('webapp/tests/') or gid == 'documents' and not p.startswith(W))
                    and p not in RUNTIME]
            paths = [p for p in paths if p in self.notes]
            done |= set(paths)
            self.sub['parts'].append(('parts-' + gid, title))
            out.append(f'<h3 id="parts-{gid}">{escape(title)}</h3>' + self.md(intro))
            if gid in ('tests', 'documents'):
                rows = ''.join(f'<tr id="{self.fid(p)}"><td><a class="c" href="{self.edit_link(p, 1)}" title="Open in VS Code"><code>{escape(Path(p).name)}</code></a></td>'
                               f'<td>{self.inline(self.notes[p]["purpose"], p)}</td></tr>' for p in paths)
                head = 'What it checks' if gid == 'tests' else 'What it does'
                out.append(f'<div class="tw"><table class="two"><thead><tr><th scope="col">File</th><th scope="col">{head}</th></tr></thead><tbody>{rows}</tbody></table></div>')
            else:
                out += [self.card(p) for p in paths]
        for p in self.notes:
            if p not in done:
                self.problems.append(f'{self.notes[p]["from"]}: {p} is in no group')
        return '\n'.join(out)

    # ---- the page

    def build(self):
        self.date = datetime.date.today().strftime('%d %B %Y').lstrip('0')
        self.missing = {}
        self.sub, self.asked = {s: [] for s, _, _ in SECTIONS}, []
        listed = [p for p in self.notes if self.source(p)]
        self.file_no = {p: i for i, p in enumerate(listed)}
        self.fn_no, fn_rows = {}, []
        for p in listed:
            if p.startswith('webapp/tests/') or not p.startswith(W):
                continue
            for name in self.fns.get(p, {}):
                self.fn_no[(p, name)] = len(fn_rows)
                fn_rows.append((p, name))
        for p in self.notes:
            if not self.source(p) and p != M + '__init__.py':
                self.problems.append(f'{self.notes[p]["from"]}: {p} does not exist')
        for p in list(self.py) + self.page_paths:
            if p not in self.notes and (p.startswith((M, B, T, W + 'tests/')) or p.count('/') == 1):
                self.problems.append(f'{p} has no note')
        self.figs = figures.all_figures(len(self.tables), len(self.pages))
        self.used_figs, html = set(), [figures.HEADS]
        for sid, file, title in SECTIONS:
            text = self.numbers((HERE / 'sections' / (file + '.txt')).read_text(encoding='utf-8'))

            def slot(name, sid=sid):
                kind, _, arg = name.partition(':')
                if kind == 'row':
                    if sid != 'lookup':
                        return None
                    self.asked.append((f'ask-{len(self.asked) + 1}', arg))
                    return self.asked[-1][0]
                if kind == 'heading':
                    hid = sid + '-' + re.sub(r'\W+', '-', re.sub(r'[*`]', '', arg).lower()).strip('-')
                    self.sub[sid].append((hid, re.sub(r'[*`]', '', arg)))
                    return hid
                if kind == 'fig':
                    return self.figure(arg)
                if kind == 'matrix':
                    return {'shared': self.matrix_shared, 'tables': self.matrix_tables, 'pages': self.matrix_pages}[arg]()
                if kind == 'tree':
                    return self.tree()
                self.problems.append(f'{file}: unknown {{{{{name}}}}}')
                return ''
            body = self.md(text, None, slot)
            if sid in ('parts', 'routes', 'tables'):
                body += {'parts': self.parts_part, 'routes': self.routes_part, 'tables': self.tables_part}[sid]()
            tag = 'h1' if sid == 'overview' else 'h2'
            shown = 'MindVision code guide' if sid == 'overview' else title
            html.append(f'<section id="{sid}"><{tag}>{escape(shown)}</{tag}>\n{body}</section>')
        for f in self.figs:
            if f not in self.used_figs:
                self.problems.append(f'figure {f} is not used')
        main = '\n'.join(html)
        nav = ''.join(f'<li><a href="#{sid}">{escape(title)}</a>'
                      + ('<ul>' + ''.join(f'<li><a href="#{h}">{escape(t)}</a></li>' for h, t in self.sub[sid]) + '</ul>' if self.sub[sid] else '') + '</li>'
                      for sid, _, title in SECTIONS)
        data = self.data(listed, fn_rows)
        page = (HERE / 'page.html').read_text(encoding='utf-8')
        for k, v in (('NAV', nav), ('MAIN', main), ('DATA', json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')),
                     ('DATE', self.date)):
            page = page.replace('%%' + k + '%%', v)
        self.check(page)
        return page

    HOOKS = {'before_request': 'Flask, before every request', 'after_request': 'Flask, after every request',
             'context_processor': 'Flask, for every page it builds', 'errorhandler': 'Flask, when a request fails',
             'url_build_error_handlers': 'Flask, when it cannot build the address of a page'}

    def other_user(self, path, info):
        """Who uses a function that no other function names: Flask, the live connection, or nobody."""
        for d in info.get('decorators', []):
            for hook, text in self.HOOKS.items():
                if '.' + hook in d:
                    return text
        if info.get('event'):
            pages = [p['path'].split('/')[-1] for p in self.pages.values() if info['event'] in p['emits']]
            if info['event'] == 'disconnect':
                return 'the live connection, when a page is closed or loses its connection'
            return ', '.join(pages) + f', through the live event {info["event"]}' if pages else f'nothing in the system sends the live event {info["event"]}'
        return 'no page or link in the system' if info.get('routes') else 'nothing in the system'

    def data(self, listed, fn_rows):
        """What the page's own script needs: the code, and the connections of every function."""
        no = {f: i for i, f in enumerate(fn_rows)}

        def refs(pairs):
            return [no[p] for p in pairs if p in no]
        functions = []
        for f in fn_rows:
            info = self.fns[f[0]][f[1]]
            by = refs(self.called_by.get(f, []))
            extra = []
            if f in self.from_markup:
                extra.append('a button or field on the page')
            if f in self.from_script:
                extra.append('the script of a page, when it loads or when something happens on it' if f[0].endswith('base.html') else 'the page itself, when it loads or when something happens on it')
            for p in self.top_calls.get(f, []):
                if p == f[0]:
                    extra.append('this file itself, only when it is run on its own' if f in self.alone else 'this file itself, when it is loaded')
                elif p in self.notes and not p.startswith('webapp/tests/'):
                    extra.append(Path(p).name)
            extra += [f'the page {Path(p).name}' for p in self.from_page.get(f, [])]
            links = [Path(p).name for p in self.linked.get(f, []) if p not in self.from_page.get(f, [])]
            if links:
                extra.append('links on ' + (', '.join(links) if len(links) < 5 else f'{len(links)} pages'))
            tests = {p for p, _ in self.called_by.get(f, []) if p not in self.file_no or p.startswith('webapp/tests/')}
            tests |= {p for p in self.top_calls.get(f, []) if p.startswith('webapp/tests/')}
            if tests:
                extra.append(', '.join(sorted(Path(p).name for p in tests)) if len(tests) < 4 else f'{len(tests)} test scripts')
            said = self.notes[f[0]]['usedby'].get(f[1])
            if said:
                extra.append(said)
            elif not by and not any(extra):
                extra.append(self.other_user(f[0], info))
            t = info.get('tables') or {}
            functions.append([self.fn_id(*f), f[1], self.file_no[f[0]], info['line'], info['end'], refs(self.calls.get(f, [])), by, [e for e in extra if e],
                              [[x, ('r' if 'read' in k else '') + ('w' if set(k) & {'insert', 'update', 'delete'} else '')] for x, k in t.items()]])
        search = []
        # The last number moves a result up or down: the system itself comes before the scripts and tests
        def weight(p):
            return 0 if p in self.runtime else -2 if p in self.page_paths else -30
        for sid, _, title in SECTIONS:
            search.append([title, sid, 'Section', '', 4])
            search += [[t, h, title, '', -8 if sid in ('routes', 'tables') else 0] for h, t in self.sub[sid]]
        search += [[text, rid, 'Question' if text.endswith('?') else 'To change', '', 15] for rid, text in self.asked]
        search += [[Path(p).name, self.fid(p), 'File', self.notes[p]['title'], 9 + weight(p)] for p in self.notes]
        search += [[t, 'table-' + t, 'Table', '', 9] for t in self.tables]
        search += [[' '.join(r['methods']) + ' ' + r['rule'], self.fn_id(r['path'], r['fn']), 'Address', '', -4] for r in self.routes]
        search += [[name, self.fn_id(p, name), 'Function in ' + Path(p).name, '', weight(p)] for p, name in fn_rows]
        for p, note in self.notes.items():
            for kind, names, _ in note['items']:
                if kind == 'const':
                    search += [[n, self.const_id(p, n) if n in self.consts.get(p, {}) else self.const_id(p, names[0]), 'Name in ' + Path(p).name, '', weight(p) - 3] for n in names]
        for c, homes in self.column_home.items():
            search += [[c, 'table-' + t, 'Column of ' + t, '', -12] for t in homes]
        return {'root': self.root.as_posix().replace(' ', '%20'), 'files': [[p, self.source(p)] for p in listed], 'fns': functions, 'search': search}

    def check(self, page):
        """Every link inside the page must lead somewhere, and every id may exist only once."""
        body = page.split('<script type="application/json"')[0]
        ids = re.findall(r'\sid="([^"]+)"', body)
        for i in sorted({i for i in ids if ids.count(i) > 1}):
            self.problems.append(f'id used twice: {i}')
        have = set(ids)
        for h in sorted(set(re.findall(r'href="#([^"]*)"', body)) - have):
            self.problems.append(f'link to #{h} leads nowhere')

    def report(self):
        out = []
        for path in self.runtime:
            wanted = {n for u in self.runtime for n in self.uses.get(u, {}).get(path, [])}
            bare = [c for c in self.consts[path] if c in wanted and not c.endswith('_bp') and not self.noted_const(path, c)]
            if bare:
                out.append(f'Names other files take from {Path(path).name}, without an explanation: {", ".join(bare)}')
        for group, title in (('runtime', 'Functions of the system without an explanation'), ('page', 'Page functions without an explanation'),
                             ('script', 'Script functions listed by name only')):
            files = self.missing.get(group, [])
            if files:
                out.append(f'{title}: {sum(len(m) for _, m in files)}')
                out += [f'    {p}: {", ".join(m)}' for p, m in files] if group != 'script' else [f'    {Path(p).name}: {len(m)}' for p, m in files]
        out.append(f'Problems: {len(self.problems)}')
        out += ['    ' + p for p in dict.fromkeys(self.problems)]
        return '\n'.join(out)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=str(HERE.parents[1]))
    ap.add_argument('--out')
    ap.add_argument('--names', action='store_true', help='also list names in the text that could not be linked')
    a = ap.parse_args()
    root = Path(a.root).resolve()
    out = Path(a.out) if a.out else root / 'Documentation' / 'MindVision_Code_Guide.html'
    guide = Guide(root)
    page = guide.build()
    out.write_text(page, encoding='utf-8', newline='\n')
    print(f'{out}: {len(page.encode("utf-8")) / 1e6:.1f} MB, {len(guide.fn_no)} functions, {len(guide.routes)} addresses, {len(guide.tables)} tables')
    print(guide.report())
    if a.names:
        print('Names without a link:')
        for n, where in sorted(guide.unlinked.items(), key=lambda x: x[0].lower()):
            print('   ', n, '|', ', '.join(sorted(where)))


if __name__ == '__main__':
    main()
