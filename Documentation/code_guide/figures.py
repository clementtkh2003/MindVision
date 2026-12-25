"""The diagrams of the code guide, drawn as SVG. Each function returns (svg, caption)."""
from html import escape


# The arrow heads. They are put into the page once and used by every drawing.
HEADS = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false">' '<defs><marker id="f-head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         '<path d="M0 0L10 5L0 10z" class="f-head"/></marker>'
         '<marker id="f-head-r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         '<path d="M0 0L10 5L0 10z" class="f-head"/></marker>'
         '<marker id="f-head-no" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
         '<path d="M0 0L10 5L0 10z" class="f-head-no"/></marker></defs>' + '</svg>')


class Fig:
    """A small helper: boxes, bands and arrows on one drawing. Sizes are in pixels at full width (920)."""

    def __init__(self, w, h, label):
        self.w, self.h, self.label, self.back, self.lines, self.front = w, h, label, [], [], []

    def band(self, x, y, w, h, title='', cls=''):
        self.back.append(f'<rect class="f-band {cls}" x="{x}" y="{y}" width="{w}" height="{h}" rx="10"/>')
        if title:
            self.front.append(f'<text class="f-bandt" x="{x + 12}" y="{y + 19}">{escape(title)}</text>')

    def box(self, x, y, w, h, title, sub=(), cls='', link=None):
        """title: one line or a list of lines; sub: lines of smaller text. Text is centred in the box."""
        title = [title] if isinstance(title, str) else list(title)
        sub = [sub] if isinstance(sub, str) else list(sub)
        total = 17 * len(title) + 15.5 * len(sub)
        ty = y + (h - total) / 2 + 12.5
        out = [f'<g class="f-box {cls}">', f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8"/>']
        for t in title:
            out.append(f'<text class="f-t" x="{x + w / 2:g}" y="{ty:g}">{escape(t)}</text>')
            ty += 17
        ty -= 0.5
        for t in sub:
            out.append(f'<text class="f-s" x="{x + w / 2:g}" y="{ty:g}">{escape(t)}</text>')
            ty += 15.5
        out.append('</g>')
        body = ''.join(out)
        self.front.append(f'<a href="#{link}">{body}</a>' if link else body)

    def arrow(self, pts, label='', at=None, cls='', anchor='middle', both=False):
        d = 'M' + ' L'.join(f'{a:g} {b:g}' for a, b in pts)
        start = ' marker-start="url(#f-head-r)"' if both else ''
        self.lines.append(f'<path class="f-line {cls}" d="{d}" marker-end="url(#f-head{"-no" if "no" in cls.split() else ""})"{start}/>')
        if label:
            lx, ly = at
            for i, t in enumerate(label if isinstance(label, (list, tuple)) else [label]):
                self.front.append(f'<text class="f-l {cls}" x="{lx:g}" y="{ly + 14.5 * i:g}" text-anchor="{anchor}">{escape(t)}</text>')

    def line(self, pts, cls=''):
        d = 'M' + ' L'.join(f'{a:g} {b:g}' for a, b in pts)
        self.lines.append(f'<path class="f-line {cls}" d="{d}"/>')

    def text(self, x, y, t, cls='f-l', anchor='middle'):
        self.front.append(f'<text class="{cls}" x="{x:g}" y="{y:g}" text-anchor="{anchor}">{escape(t)}</text>')

    def svg(self):
        return (f'<svg viewBox="0 0 {self.w} {self.h}" role="img" aria-label="{escape(self.label, quote=True)}" '
                f'style="--fw:{self.w}px">{"".join(self.back)}{"".join(self.lines)}{"".join(self.front)}</svg>')


def fig_map(n_tables, n_pages):
    f = Fig(920, 668, 'System map: the pages in the browser send requests to app.py, which passes them to eleven route modules. '
                      'These use common.py, which uses the encryption, the AI engine and the database. The alert service sends emails.')
    f.band(8, 8, 904, 106, f'In the browser: {n_pages} HTML files in templates/ and one stylesheet')
    f.box(24, 38, 280, 62, 'Client pages', ['Dashboard, My journal, My progress,', 'My safety plan, Messages, video call'])
    f.box(320, 38, 280, 62, 'Counselor pages', ['Dashboard, client record,', 'feedback reports, video call'])
    f.box(616, 38, 280, 62, 'Admin pages', ['Dashboard, system health,', 'record access, feedback reports'])
    f.arrow([(200, 114), (200, 168)], ['requests for', 'pages and data'], (210, 138), anchor='start')
    f.arrow([(430, 168), (430, 114)], ['live connection for chat', 'and video set-up'], (440, 138), anchor='start', both=True)
    f.box(8, 168, 622, 50, 'app.py', 'starts the server, checks every request and passes it to the right module', link='file-app')
    f.arrow([(319, 218), (319, 248)])
    f.band(8, 248, 622, 156, '11 route modules in modules/')
    names = [('1 Accounts', 'auth_module'), ('2 Assessments', 'assessment_module'), ('3 AI tools', 'ai_profiling_module'), ('4 Triage', 'triage_module'),
             ('5 Progress', 'progress_module'), ('6 Sessions', 'appointment_module'), ('7 Chat and video', 'chat_module'), ('8 Library', 'library_module'),
             ('9 Feedback', 'feedback_module'), ('10 Notifications', 'notification_module'), ('11 Dashboards, health', 'system_incident_module')]
    for i, (n, mod) in enumerate(names):
        f.box(22 + (i % 4) * 150, 278 + (i // 4) * 41, 144, 33, n, cls='small', link='file-' + mod)
    f.arrow([(319, 404), (319, 434)])
    f.box(8, 434, 622, 50, 'common.py', 'database connections, sign-in check, access rules, rules used by several modules', link='file-common')
    f.arrow([(60, 484), (60, 606)], 'SQL', (70, 550), anchor='start')
    f.arrow([(212, 484), (212, 514)])
    f.arrow([(475, 484), (475, 514)])
    f.box(120, 514, 184, 50, 'crypto_service.py', 'encrypts private text', link='file-crypto_service')
    f.box(320, 514, 310, 50, 'risk_analyzer.py', 'the AI engine: wording check, model, decision', link='file-risk_analyzer')
    f.arrow([(475, 564), (475, 606)])
    f.box(8, 606, 296, 50, 'MySQL database', f'{n_tables} tables, designed in schema.sql', cls='store', link='tables')
    f.box(320, 606, 310, 50, 'AI model files', 'run 13 for the types, run 6 for the severity', cls='store')
    # right column
    f.arrow([(630, 193), (790, 193), (790, 248)], 'starts the worker', (712, 185))
    f.box(680, 248, 232, 156, 'alert_service.py', ['writes the alert emails, and works', 'in the background every', '20 seconds: reminders, repeated', 'alerts, sending emails'], link='file-alert_service')
    f.arrow([(630, 326), (680, 326)])
    f.text(655, 318, 'alerts')
    f.arrow([(730, 404), (730, 459), (630, 459)], 'uses', (740, 436), anchor='start')
    f.arrow([(850, 404), (850, 514)])
    f.box(680, 514, 232, 50, 'mail_service.py', 'sends one email: codes and alerts', link='file-mail_service')
    f.arrow([(796, 564), (796, 606)])
    f.box(680, 606, 232, 50, 'Mail server', 'outside the system', cls='store')
    return f.svg(), ('The whole system. The names are links. Not drawn: module 1 also uses mail_service.py directly, to send codes.')


def fig_request():
    f = Fig(920, 262, 'One request passes five checks in order: the form of the data, the sign-in and role, the access to this client, '
                      'the rules of the route, and the save. Each check can refuse the request.')
    steps = [('Browser', ['a click sends', 'a request'], None),
             ('app.py', ['is the data in', 'the right form?'], ['400', 'wrong form']),
             ('Sign-in and role', ['account active?', 'right role?'], ['401 or 403', 'or the login page']),
             ('Access', ['may this person', 'see this client?'], ['403', 'not allowed']),
             ('The route', ['checks the input,', 'does the work'], ['400, 404 or 409', 'with the reason']),
             ('Save and answer', ['commit, then', 'JSON or a page'], ['500', 'everything is undone'])]
    w, gap, x, y, h = 132, 24, 4, 58, 80
    f.line([(4 + w + gap, 40), (4 + w + gap, 30), (916, 30), (916, 40)], 'thin')
    f.text((4 + w + gap + 916) / 2, 20, 'app.py measures the time of this part, for the health page')
    for i, (t, sub, no) in enumerate(steps):
        f.box(x, y, w, h, t, sub)
        if i:
            f.arrow([(x - gap, y + h / 2), (x, y + h / 2)])
        if no:
            f.arrow([(x + w / 2, y + h), (x + w / 2, 186)], cls='no')
            f.box(x, 186, w, 54, no[0], no[1], cls='refuse')
        x += w + gap
    return f.svg(), 'One request. Each downward arrow is a refusal: the request ends there, with the number shown.'


def fig_journal():
    f = Fig(920, 420, 'A journal is read by a wording check and by the AI model. Both feed one decision with three outcomes: Severe, Moderate or no case. '
                      'Severe and Moderate open a case, choose a counselor and send an alert.')
    f.box(6, 166, 112, 60, ['Journal text'], ['up to 10,000', 'characters'])
    f.arrow([(118, 186), (142, 186), (142, 108), (166, 108)])
    f.arrow([(118, 206), (142, 206), (142, 282), (166, 282)])
    f.box(166, 70, 178, 76, 'Wording check', ['crisis phrases and', 'warning signs, no AI'])
    f.box(166, 244, 178, 76, 'AI model', ['nine probabilities:', 'Normal and 8 issues'])
    f.arrow([(344, 108), (372, 108), (372, 178), (398, 178)])
    f.arrow([(344, 268), (372, 268), (372, 212), (398, 212)])
    f.box(398, 156, 134, 78, 'Decision', ['triage_decision'], cls='key')
    f.arrow([(532, 172), (556, 172), (556, 76), (580, 76)])
    f.arrow([(532, 195), (580, 195)])
    f.arrow([(532, 218), (556, 218), (556, 314), (580, 314)])
    f.box(580, 40, 158, 72, 'Severe', ['crisis wording', 'or danger to others'], cls='sev')
    f.box(580, 154, 158, 82, 'Moderate', ['a warning sign, or', 'Suicidal risk of', '15% or more'], cls='mod')
    f.box(580, 278, 158, 72, 'No case', ['only the profile', 'is saved'])
    f.arrow([(738, 76), (774, 76)])
    f.arrow([(738, 195), (756, 195), (756, 92), (774, 92)])
    f.box(774, 48, 140, 60, ['Open or raise', 'the case'])
    f.arrow([(844, 108), (844, 138)])
    f.box(774, 138, 140, 60, ['Choose the', 'counselor'])
    f.arrow([(844, 198), (844, 228)])
    f.box(774, 228, 140, 60, ['Write the timeline', 'and send the alert'])
    f.arrow([(255, 320), (255, 380), (398, 380)], 'if Depression is the', (268, 352), cls='dash', anchor='start')
    f.text(268, 367, 'most likely type', anchor='start')
    f.box(398, 350, 158, 60, 'Depression severity', ['only shown, never', 'used to decide'], cls='soft')
    return f.svg(), 'From a journal to a case. The words and the AI model are checked separately, and either one can open a case.'


def fig_case():
    f = Fig(920, 380, 'A case starts in Phase 1, waiting for the client\'s own counselor or in the shared queue. After a consultation the counselor '
                      'validates it in Phase 2, and later archives it. A change of counselor transfers it and opens a new one.')
    f.band(150, 8, 436, 266, 'Phase 1: automatic priority')
    f.band(604, 8, 152, 266, 'Phase 2')
    f.box(6, 104, 118, 74, 'Serious result', ['of a journal or', 'questionnaire'])
    f.arrow([(124, 124), (140, 124), (140, 76), (166, 76)])
    f.arrow([(124, 158), (140, 158), (140, 216), (166, 216)])
    f.box(166, 40, 196, 72, ['With the client\'s', 'own counselor'], 'status: Pending Validation')
    f.box(166, 180, 196, 72, 'In the shared queue', ['status: Pending Validation', 'or Pending'])
    f.arrow([(264, 112), (264, 180)], ['counselor suspended', 'or on leave'], (274, 142), cls='dash', anchor='start')
    f.arrow([(362, 216), (430, 216)], 'Accept', (396, 208))
    f.box(430, 180, 140, 72, 'Accepted', ['a counselor', 'took the case'])
    f.arrow([(500, 180), (500, 112)])
    f.arrow([(362, 76), (430, 76)])
    f.box(430, 40, 140, 72, 'Consultation', ['chat, video call', 'or session'], cls='key')
    f.arrow([(570, 76), (616, 76)])
    f.box(616, 40, 128, 72, 'Validated', ['level, type and', 'notes confirmed'])
    f.arrow([(744, 76), (790, 76)])
    f.box(790, 40, 122, 72, 'Archived', ['closed'])
    f.arrow([(500, 274), (500, 338), (616, 338)], 'the client changes counselor', (490, 330), anchor='end')
    f.box(616, 304, 140, 66, 'Transferred', ['closed; a new case', 'starts in the queue'])
    f.arrow([(680, 274), (680, 304)])
    return f.svg(), ('The life of a case. A Severe case can be archived only after it is validated. '
                     'A new serious result after Accepted or Validated opens a second case.')


def fig_video():
    f = Fig(920, 500, 'Sequence of a video call. The first person joins and waits, the second joins, the browsers exchange an offer, an answer and '
                      'network addresses through the server, and then sound and picture go directly between the browsers.')
    a, s, b = 130, 460, 790
    for x, t, sub in ((a, 'First browser', 'client or counselor'), (s, 'Server', 'chat_module.py'), (b, 'Second browser', 'the other person')):
        f.box(x - 90, 8, 180, 48, t, sub)
        f.line([(x, 56), (x, 488)], 'life')
    y = 88
    f.arrow([(a, y), (s, y)], 'rtc_join: I am in the room', ((a + s) / 2, y - 7))
    y = 122
    f.arrow([(s, y), (b, y)], 'a notification, and a banner on the Messages page', ((s + b) / 2, y - 7), cls='dash')
    y = 160
    f.arrow([(b, y), (s, y)], 'rtc_join', ((s + b) / 2, y - 7))
    y = 178
    f.box(s - 118, y, 236, 34, 'writes the "Video call" row', cls='small soft')
    y = 246
    f.arrow([(s, y), (a, y)], 'rtc_peer_joined: start now', ((a + s) / 2, y - 7))
    y = 284
    f.arrow([(a, y), (s, y)], 'rtc_offer', ((a + s) / 2, y - 7))
    f.arrow([(s, y), (b, y)], 'passed on', ((s + b) / 2, y - 7))
    y = 322
    f.arrow([(b, y), (s, y)], 'rtc_answer', ((s + b) / 2, y - 7))
    f.arrow([(s, y), (a, y)], 'passed on', ((a + s) / 2, y - 7))
    y = 360
    f.arrow([(a, y), (s, y)], 'rtc_ice_candidate: network addresses', ((a + s) / 2, y - 7), both=True)
    f.arrow([(s, y), (b, y)], 'both ways', ((s + b) / 2, y - 7), both=True)
    y = 418
    f.back.append(f'<rect class="f-direct" x="{a}" y="{y - 24}" width="{b - a}" height="44" rx="8"/>')
    f.arrow([(a, y + 8), (b, y + 8)], 'sound and picture, encrypted, directly between the two browsers', (s, y - 6), cls='bold', both=True)
    y = 472
    f.arrow([(a, y), (s, y)], 'rtc_leave', ((a + s) / 2, y - 7))
    f.arrow([(s, y), (b, y)], 'rtc_peer_left', ((s + b) / 2, y - 7))
    return f.svg(), 'A video call, from top to bottom. The server only helps the two browsers find each other.'


def fig_tables():
    f = Fig(920, 470, 'How the tables are linked: User has a Client or Counselor row. Assessments belong to a client. Cases, sessions, messages, notes and '
                      'safety plans belong to a client and a counselor. Working hours and leave belong to a counselor.')

    def t(x, y, name, w=164):
        f.box(x, y, w, 30, name, cls='small', link='table-' + name)

    f.band(8, 8, 186, 214, 'About one user')
    for i, n in enumerate(('AuthCode', 'Notification', 'EmailOutbox', 'ResourceLibrary', 'RecordAccessLog')):
        t(19, 36 + i * 36, n)
    f.box(378, 14, 164, 40, 'User', 'everyone who can sign in', cls='key', link='table-User')
    f.arrow([(378, 34), (194, 34)])
    f.arrow([(420, 54), (420, 76), (290, 76), (290, 112)])
    f.arrow([(500, 54), (500, 76), (640, 76), (640, 112)])
    f.box(208, 112, 164, 40, 'Client', 'details of a client', cls='key', link='table-Client')
    f.box(558, 112, 164, 40, 'Counselor', 'details of a counselor', cls='key', link='table-Counselor')
    f.band(8, 262, 186, 104, 'About one client')
    t(19, 290, 'ClinicalAssessment')
    t(19, 328, 'AIRiskProfile')
    f.arrow([(250, 152), (250, 312), (194, 312)])
    f.band(284, 196, 362, 202, 'About a client and a counselor together')
    t(296, 226, 'TriageRecord')
    t(470, 226, 'TriageHistory')
    f.arrow([(460, 241), (470, 241)])
    t(296, 266, 'Appointment')
    t(470, 266, 'Feedback')
    f.arrow([(460, 281), (470, 281)])
    t(296, 306, 'Chat')
    t(470, 306, 'ClinicalProgress')
    t(296, 346, 'SafetyPlan')
    f.arrow([(330, 152), (330, 196)])
    f.arrow([(600, 152), (600, 196)])
    f.band(726, 262, 186, 104, 'About one counselor')
    t(737, 290, 'CounselorHours')
    t(737, 328, 'CounselorLeave')
    f.arrow([(690, 152), (690, 312), (726, 312)])
    f.band(284, 414, 362, 50)
    t(296, 424, 'SystemHealthLog')
    t(470, 424, 'SystemIncident')
    f.text(270, 443, 'Linked to nothing:', anchor='end')
    return f.svg(), ('How the tables are linked. An arrow points from the main row to the rows that belong to it. Smaller links are not drawn: '
                     'an AI profile belongs to one assessment, a case names the AI profile behind it, a notification can name a session, '
                     'and the access log names the client.')


def fig_ai():
    f = Fig(920, 128, 'How the AI model reads a text: clean it, cut it into windows of 256 tokens, DistilBERT turns each window into 768 numbers, '
                      'two small layers turn them into nine scores, softmax makes probabilities, and the windows are averaged.')
    steps = [('Clean', ['text_cleaning.py:', 'words only']), ('Cut', ['windows of', '256 tokens']), ('DistilBERT', ['768 numbers', 'per window']),
             ('Two layers', ['nine scores', '(heads.npz)']), ('Softmax', ['nine probabilities', 'that add to 100%']), ('Average', ['over all windows'])]
    w, gap, x = 132, 24, 4
    for i, (t, sub) in enumerate(steps):
        f.box(x, 24, w, 80, t, sub, cls='key' if i == 2 else '')
        if i:
            f.arrow([(x - gap, 64), (x, 64)])
        x += w + gap
    return f.svg(), 'How the AI model turns a journal into nine probabilities (`predict_types`).'


def all_figures(n_tables, n_pages):
    return {'map': fig_map(n_tables, n_pages), 'request': fig_request(), 'journal': fig_journal(), 'case': fig_case(),
            'video': fig_video(), 'tables': fig_tables(), 'ai': fig_ai()}
