"""Reads the facts of the MindVision code from the files themselves: functions, addresses, roles, tables, imports, page calls.
Used by build_guide.py. It only reads files; it never runs the system."""
import ast
import hashlib
import re


def read(path):
    return path.read_text(encoding='utf-8', errors='replace')


def table_columns(schema):
    """{table: [{name, type, note, link, key}]} from schema.sql, in the order of the file."""
    out = {}
    for m in re.finditer(r'CREATE TABLE(?: IF NOT EXISTS)?\s+`?(\w+)`?\s*\((.*?)\n\);', schema, re.S | re.I):
        cols, links, keys = [], {}, []
        for line in m.group(2).split('\n'):
            line = line.strip()
            fk = re.match(r'FOREIGN KEY\s*\((\w+)\)\s*REFERENCES\s+(\w+)\s*\((\w+)\)', line, re.I)
            pk = re.match(r'PRIMARY KEY\s*\(([^)]*)\)', line, re.I)
            col = re.match(r'([a-z_]+)\s+([A-Z]+(?:\([^)]*\))?)\s*([^,]*?),?\s*(?:--\s*(.*))?$', line)
            if fk:
                links[fk.group(1)] = fk.group(2)
            elif pk:
                keys = [c.strip() for c in pk.group(1).split(',')]
            elif col and not line.startswith('--'):
                rest = col.group(3).upper()
                cols.append({'name': col.group(1), 'type': col.group(2), 'note': (col.group(4) or '').strip(),
                             'key': 'PRIMARY KEY' in rest, 'unique': 'UNIQUE' in rest, 'required': 'NOT NULL' in rest})
        for c in cols:
            c['link'] = links.get(c['name'])
            c['key'] = c['key'] or c['name'] in keys
        out[m.group(1)] = cols
    return out


def tables_in(text, tables):
    """{table: ['read', 'insert', ...]} for the SQL found in a piece of source."""
    found = {}
    names = '|'.join(sorted(tables, key=len, reverse=True))
    for kind, pat in (('insert', rf'INSERT(?:\s+IGNORE)?\s+INTO\s+`?({names})\b'),
                      ('update', rf'UPDATE\s+`?({names})\b(?=[^;]*?\bSET\b)'),
                      ('delete', rf'DELETE\s+FROM\s+`?({names})\b'),
                      ('read', rf'(?<!DELETE )(?:FROM|JOIN)\s+`?({names})\b')):
        for m in re.finditer(pat, text, re.S):
            found.setdefault(m.group(1), set()).add(kind)
    return {k: sorted(v) for k, v in found.items()}


def called_names(node):
    """Names used by a function, in order: 'name', 'object.name' or '.name'. Functions defined inside it are left out,
    because they are listed on their own. A function that is only named (handed over, returned) counts as used too, unless
    the name is a variable of this function."""
    out = []
    a = getattr(node, 'args', None)
    own = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x} if a else set()
    own |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}

    def add(name):
        if name not in out:
            out.append(name)

    def ref(n):
        if isinstance(n, ast.Name):
            add(n.id)
        elif isinstance(n, ast.Attribute):
            add((n.value.id if isinstance(n.value, ast.Name) else '') + '.' + n.attr)

    def walk(n):
        for child in ast.iter_child_nodes(n):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            if isinstance(child, ast.Call):
                ref(child.func)
                for a in list(child.args) + [k.value for k in child.keywords]:
                    if isinstance(a, ast.Attribute):
                        ref(a)
            elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load) and child.id not in own:
                add(child.id)
            walk(child)
    for part in getattr(node, 'body', []):
        walk(ast.Module(body=[part], type_ignores=[]) if not isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) else ast.Module(body=[], type_ignores=[]))
    return out


def own_text(node, lines):
    """The source of a function without the functions defined inside it."""
    inner = {i for n in ast.walk(node) if n is not node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for i in range(n.lineno, n.end_lineno + 1)}
    return '\n'.join(lines[i - 1] for i in range(node.lineno, node.end_lineno + 1) if i not in inner)


def run_alone(node):
    """True for the `if __name__ == '__main__':` part of a file, which only runs when the file itself is started."""
    return isinstance(node, ast.If) and '__name__' in ast.unparse(node.test)


def python_facts(path, root, tables):
    src = read(path)
    tree = ast.parse(src)
    lines = src.splitlines()
    mod = {'path': path.relative_to(root).as_posix(), 'lines': len(lines), 'sha1': hashlib.sha1(src.encode('utf-8')).hexdigest()[:12],
           'src': src, 'imports': [], 'functions': [], 'constants': []}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mod['imports'] += [{'module': a.name, 'as': a.asname or a.name, 'names': []} for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            mod['imports'].append({'module': node.module or '', 'names': [(a.name, a.asname or a.name) for a in node.names]})
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            for t in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                if isinstance(t, ast.Name):
                    mod['constants'].append({'name': t.id, 'line': node.lineno, 'end': node.end_lineno})

    def visit(body, prefix=''):
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                seg = '\n'.join(lines[node.lineno - 1:node.end_lineno])
                calls = called_names(node)
                decorators = [ast.unparse(d) for d in node.decorator_list]
                info = {'name': prefix + node.name, 'line': min([node.lineno] + [d.lineno for d in node.decorator_list]), 'end': node.end_lineno,
                        'calls': calls, 'tables': tables_in(seg, tables), 'routes': [], 'roles': None, 'event': None,
                        'pages': re.findall(r"render_template\(\s*['\"]([\w.]+)['\"]", seg),
                        'sends_to': re.findall(r"url_for\(\s*['\"](?:\w+\.)?(\w+)['\"]", own_text(node, lines)),
                        'guards': [re.match(r'\w+', d).group(0) for d in decorators if re.match(r'\w+(\(|$)', d)],
                        'property': 'property' in decorators, 'decorators': decorators,
                        'attributes': sorted({n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load)})}
                for d in node.decorator_list:
                    if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == 'route':
                        methods = ['GET']
                        for kw in d.keywords:
                            if kw.arg == 'methods':
                                methods = [ast.literal_eval(e) for e in kw.value.elts]
                        info['routes'].append({'rule': ast.literal_eval(d.args[0]), 'methods': methods})
                    if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr == 'on':
                        info['event'] = ast.literal_eval(d.args[0])
                for d in decorators:
                    if d.startswith('roles_required'):
                        info['roles'] = re.findall(r"'(\w+)'", d)
                    elif d == 'login_required' and not info['roles']:
                        info['roles'] = ['any signed-in user']
                mod['functions'].append(info)
                visit(node.body, prefix + node.name + '.')
            elif isinstance(node, ast.ClassDef):
                visit(node.body, prefix + node.name + '.')
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                visit(getattr(node, 'body', []), prefix)
                visit(getattr(node, 'orelse', []), prefix)
    visit(tree.body)
    mod['tables'] = tables_in(src, tables)
    mod['calls'] = called_names(ast.Module(body=[n for n in tree.body if not run_alone(n)], type_ignores=[]))
    mod['calls_alone'] = called_names(ast.Module(body=[p for n in tree.body if run_alone(n) for p in n.body], type_ignores=[]))
    top = '\n'.join(l for i, l in enumerate(lines, 1)
                    if not any(f['line'] <= i <= f['end'] for f in mod['functions'] if '.' not in f['name']))
    mod['top_level'] = top
    return mod


def _js_end(src, start):
    """Position just after the function that starts at `start`: the matching brace, or the end of a one-line arrow function."""
    i, depth, opened, quote = start, 0, False, None
    paren = 0
    while i < len(src):
        c = src[i]
        if quote:
            if c == '\\':
                i += 1
            elif c == quote:
                quote = None
            elif quote == '`' and c == '$' and src[i + 1:i + 2] == '{':
                # skip the ${...} part of a template string, whatever is nested in it
                d, j = 1, i + 2
                while j < len(src) and d:
                    if src[j] == '`':
                        j = _skip_template(src, j)
                        continue
                    d += {'{': 1, '}': -1}.get(src[j], 0)
                    j += 1
                i = j
                continue
        elif c == '/' and src[i + 1:i + 2] == '/':
            i = src.find('\n', i)
            if i < 0:
                return len(src)
            continue
        elif c == '/' and re.search(r'(?:^|[(,=:\[!&|?{};+]|return)\s*$', src[max(0, i - 12):i]):
            i = _skip_regex(src, i)
            continue
        elif c in '\'"`':
            quote = c
        elif c == '(':
            paren += 1
        elif c == ')':
            paren -= 1
        elif c == '{' and paren == 0 or c == '{' and opened:
            depth, opened = depth + 1, True
        elif c == '}' and opened:
            depth -= 1
            if depth == 0:
                return i + 1
        elif c == ';' and not opened and paren == 0:
            return i + 1
        i += 1
    return len(src)


def _skip_regex(src, i):
    """Position just after the pattern /.../ that starts at i. A slash or quote inside [...] does not end it."""
    i, group = i + 1, False
    while i < len(src) and src[i] != '\n':
        if src[i] == '\\':
            i += 1
        elif src[i] == '[':
            group = True
        elif src[i] == ']':
            group = False
        elif src[i] == '/' and not group:
            return i + 1
        i += 1
    return i


def _skip_template(src, i):
    """Position just after the template string that starts at i."""
    i += 1
    while i < len(src):
        if src[i] == '\\':
            i += 2
            continue
        if src[i] == '`':
            return i + 1
        if src[i] == '$' and src[i + 1:i + 2] == '{':
            d, i = 1, i + 2
            while i < len(src) and d:
                if src[i] == '`':
                    i = _skip_template(src, i)
                    continue
                d += {'{': 1, '}': -1}.get(src[i], 0)
                i += 1
            continue
        i += 1
    return i


def _addresses(src):
    """(position, address) of every address the scripts of a page ask for. A changing part, ${...}, becomes ${x}."""
    for m in re.finditer(r"""([`'"])/(?:api/|login|register|logout)""", src):
        quote, start = m.group(1), m.start() + 1
        end = (_skip_template(src, m.start()) if quote == '`' else src.find(quote, start) + 1) - 1
        text, out, i = src[start:end], '', 0
        while i < len(text):
            if text.startswith('${', i):
                depth, i = 1, i + 2
                while i < len(text) and depth:
                    if text[i] == '`':
                        i = _skip_template(text, i)
                        continue
                    depth += {'{': 1, '}': -1}.get(text[i], 0)
                    i += 1
                out += '${x}'
            else:
                out, i = out + text[i], i + 1
        if not re.search(r'\s', out):
            yield m.start(), out


def page_facts(path, root):
    src = read(path)

    def line_of(pos):
        return src.count('\n', 0, pos) + 1
    found = []
    for m in re.finditer(r'^[ \t]*(?:window\.(\w+)\s*=\s*(?:async\s+)?function|(?:async\s+)?function\s+(\w+))\s*\(', src, re.M):
        found.append((m.group(1) or m.group(2), m.start() + len(m.group(0)) - len(m.group(0).lstrip()), m.end() - 1))
    for m in re.finditer(r'^[ \t]*(?:const|let|var)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>', src, re.M):
        found.append((m.group(1), m.start() + len(m.group(0)) - len(m.group(0).lstrip()), m.end()))
    urls = [{'url': u, 'line': line_of(pos)} for pos, u in _addresses(src)]
    fx = []
    for name, start, after in sorted(found, key=lambda x: x[1]):
        end = _js_end(src, after)
        fx.append({'name': name, 'line': line_of(start), 'end': line_of(end - 1), 'body': src[start:end]})
    for f in fx:
        around = [g for g in fx if g is not f and g['line'] <= f['line'] and f['end'] <= g['end'] and f['body'] in g['body'] and f['body'] != g['body']]
        f['parent'] = min(around, key=lambda g: g['end'] - g['line']) if around else None
    for f in fx:
        f['full'] = f['name']
        g = f['parent']
        while g:
            f['full'] = g['name'] + '.' + f['full']
            g = g['parent']
    for f in fx:
        inner = [g for g in fx if g is not f and f['line'] <= g['line'] and g['end'] <= f['end']]
        f['urls'] = [u['url'] for u in urls if f['line'] <= u['line'] <= f['end']
                     and not any(g['line'] <= u['line'] <= g['end'] for g in inner)]
    for f in fx:
        f['name'] = f.pop('full')
        del f['parent']
    return {'path': path.relative_to(root).as_posix(), 'lines': len(src.splitlines()), 'sha1': hashlib.sha1(src.encode('utf-8')).hexdigest()[:12],
            'src': src, 'functions': fx, 'urls': urls,
            'links': sorted(set(re.findall(r'href="(/[^"#?]*)', src))
                            | {a for a in re.findall(r"""['`](/[a-z_][^'`"#?\s]*)""", src) if not a.startswith(('/api/', '/static/'))}),
            'extends': (re.search(r"{%\s*extends\s+['\"]([^'\"]+)", src) or [None, None])[1],
            'emits': sorted(set(re.findall(r"""\.emit\(\s*['"](\w+)['"]""", src))),
            'listens': sorted(set(re.findall(r"""ocket\w*\.on\(\s*['"](\w+)['"]""", src)))}


def collect(root):
    web = root / 'webapp'
    schema = read(web / 'schema.sql')
    columns = table_columns(schema)
    python = {}
    for d in (web, web / 'modules', web / 'backend', web / 'tests', root / 'Documentation/diagrams/src', root / 'Submission/sources',
              root / 'Documentation/Presentation', root / 'Documentation/Presentation/video_scripts'):
        if d.is_dir():
            for p in sorted(d.glob('*.py')):
                python[p.relative_to(root).as_posix()] = python_facts(p, root, list(columns))
    pages = {p.name: page_facts(p, root) for p in sorted((web / 'templates').glob('*.html'))}
    return {'tables': columns, 'python': python, 'pages': pages, 'schema': schema, 'style': read(web / 'static' / 'style.css')}
