"""The report's project charts (Chapter 3), context, data flow, use case and system flow diagrams (Chapter 4) and the sign-in,
booking and email flows (Chapter 5), written from the code on 29 Dec 2026.
Run: webapp/venv/Scripts/python.exe -I Documentation/diagrams/src/figures_design.py   then render.ps1 "<name> <height> <width>" per line."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svgfig import Fig
from figgen import STYLES, ARROW


def project1():
    f = Fig('fig3_2_project1_flow', 732, 550)
    X = [6, 203, 400, 597]; W = 125; cx = [x + W / 2 for x in X]
    def b(c, y, t, h=44): f.box(X[c], y, W, h, t, size=12.5)
    f.oval(X[0], 8, W, 44, 'Start')
    b(0, 90, 'FYP briefing'); b(0, 172, ['Approach a', 'supervisor']); b(0, 254, ['Write the project', 'summary'])
    f.diamond(X[0] - 2, 346, W + 4, 84, ['Supervisor', 'approval?'])
    for y1, y2 in ((52, 88), (134, 170), (216, 252), (298, 344)): f.line([(cx[0], y1), (cx[0], y2)])
    f.line([(X[0] + W + 2, 388), (157, 388), (157, 276), (X[0] + W + 2, 276)], 'No', (157, 330))
    f.line([(cx[0], 430), (cx[0], 540), (178, 540), (178, 30), (cx[1], 30), (cx[1], 48)], 'Yes', (cx[0], 470))
    b(1, 50, ['Submit the', 'project summary'])
    f.diamond(X[1] - 2, 130, W + 4, 84, ['Committee', 'approval?'])
    b(1, 256, ['Revise the', 'project summary'])
    f.diamond(X[1] - 2, 336, W + 4, 84, ['Correction', 'needed?'])
    b(1, 462, 'Write the proposal')
    f.line([(cx[1], 94), (cx[1], 128)]); f.line([(cx[1], 214), (cx[1], 254)], 'Yes'); f.line([(cx[1], 300), (cx[1], 334)]); f.line([(cx[1], 420), (cx[1], 460)], 'No')
    f.line([(X[1] + W + 2, 172), (354, 172), (354, 72), (X[1] + W + 2, 72)], 'No', (354, 122))
    f.line([(X[1] + W + 2, 378), (354, 378), (354, 278), (X[1] + W + 2, 278)], 'Yes', (354, 328))
    f.line([(cx[1], 506), (cx[1], 540), (375, 540), (375, 30), (cx[2], 30), (cx[2], 48)])
    b(2, 50, 'Submit the proposal'); b(2, 153, 'Defend the proposal'); b(2, 256, 'Revise the proposal')
    f.diamond(X[2] - 2, 336, W + 4, 84, ['Correction', 'needed?'])
    f.line([(cx[2], 94), (cx[2], 151)]); f.line([(cx[2], 197), (cx[2], 254)]); f.line([(cx[2], 300), (cx[2], 334)])
    f.line([(X[2] + W + 2, 378), (551, 378), (551, 278), (X[2] + W + 2, 278)], 'Yes', (551, 328))
    f.line([(cx[2], 420), (cx[2], 540), (572, 540), (572, 30), (cx[3], 30), (cx[3], 48)], 'No', (cx[2], 462))
    b(3, 50, ['Write the full', 'Project 1 report']); b(3, 153, ['Submit the progress', 'report']); b(3, 256, ['Give the progress', 'presentation'])
    f.oval(X[3], 359, W, 44, ['Project 1 ends'])
    f.line([(cx[3], 94), (cx[3], 151)]); f.line([(cx[3], 197), (cx[3], 254)]); f.line([(cx[3], 300), (cx[3], 357)])
    f.save()


def project2():
    f = Fig('fig3_3_project2_flow', 732, 364)
    X = [6, 203, 400, 597]; W = 125; cx = [x + W / 2 for x in X]
    def b(c, y, t, h=44): f.box(X[c], y, W, h, t, size=12.5)
    f.oval(X[0], 50, W, 44, 'Start'); b(0, 128, ['Develop the', 'system']); b(0, 206, ['Submit the progress', 'report']); b(0, 284, ['Give the progress', 'presentation'])
    for y1, y2 in ((94, 126), (172, 204), (250, 282)): f.line([(cx[0], y1), (cx[0], y2)])
    f.line([(cx[0], 328), (cx[0], 356), (170, 356), (170, 26), (cx[1], 26), (cx[1], 48)])
    b(1, 50, 'Test the system'); f.diamond(X[1] - 2, 140, W + 4, 84, ['Errors', 'found?']); b(1, 284, ['Give the final', 'presentation'])
    f.line([(cx[1], 94), (cx[1], 138)]); f.line([(cx[1], 224), (cx[1], 282)], 'No')
    f.line([(X[1] + W + 2, 182), (354, 182), (354, 72), (X[1] + W + 2, 72)], ['Yes:', 'debug'], (354, 126))
    f.line([(cx[1], 328), (cx[1], 356), (378, 356), (378, 26), (cx[2], 26), (cx[2], 48)])
    b(2, 50, ['Submit the final', 'report']); f.diamond(X[2] - 2, 140, W + 4, 84, ['Correction', 'needed?']); b(2, 284, ['Supervisor and', 'examiner approval'])
    f.line([(cx[2], 94), (cx[2], 138)]); f.line([(cx[2], 224), (cx[2], 282)], 'No')
    f.line([(X[2] + W + 2, 182), (551, 182), (551, 72), (X[2] + W + 2, 72)], 'Yes', (551, 126))
    f.line([(cx[2], 328), (cx[2], 356), (575, 356), (575, 26), (cx[3], 26), (cx[3], 48)])
    b(3, 50, ['Submit the thesis,', 'source code and', 'article summary'], 62); f.oval(X[3], 160, W, 44, 'Project 2 ends')
    f.line([(cx[3], 112), (cx[3], 158)])
    f.save()


def gantt():
    f = Fig('fig3_4_gantt', 760, 622)
    L, C = 214, 39                                    # width of the task column and of one week
    def weeks(y, title):
        f.shape(f'<rect x="0" y="{y}" width="760" height="26" fill="{ARROW}"/>')
        f.text(10, y + 13, title, 13, True, 'start', '#fff')
        for i in range(14): f.text(L + C * i + C / 2, y + 13, f'W{i + 1}', 12, True, color='#fff')
        return y + 26
    def phase(y, name, a, b, tasks, style):
        fill, edge = STYLES[style]; h = 24 + 22 * len(tasks)
        f.shape(f'<rect x="0" y="{y}" width="760" height="{h}" fill="{fill}" fill-opacity="0.45"/>')
        for i in range(15): f.shape(f'<path d="M{L + C * i},{y} V{y + h}" stroke="#fff" stroke-width="1.5"/>')
        f.text(8, y + 12, name, 12.5, True, 'start')
        f.shape(f'<rect x="{L + C * (a - 1) + 2}" y="{y + 6}" width="{C * (b - a + 1) - 4}" height="12" rx="3" fill="{edge}"/>')
        for i, (t, p, q) in enumerate(tasks):
            yy = y + 24 + 22 * i
            f.text(20, yy + 10, t, 12.5, False, 'start')
            f.shape(f'<rect x="{L + C * (p - 1) + 4}" y="{yy + 3}" width="{C * (q - p + 1) - 8}" height="14" rx="7" fill="{fill}" stroke="{edge}" stroke-width="1.5"/>')
        return y + h + 3
    y = weeks(0, 'FYP 1')
    y = phase(y, 'Phase 1: Initiation and title', 1, 3, [('Secure supervisor and title', 1, 1), ('Write and submit the summary', 1, 1), ('Approval; activate the FYP system', 3, 3)], 'yellow')
    y = phase(y, 'Phase 2: Research and proposal', 4, 7, [('Conduct the literature review', 4, 5), ('Develop the design framework', 5, 6), ('Submit and defend the proposal', 6, 7)], 'red')
    y = phase(y, 'Phase 3: Design and reporting', 8, 14, [('Design the SDLC checkpoints', 8, 10), ('Design and try out the system', 11, 13), ('Give the progress presentation', 14, 14), ('Submit the progress report', 14, 14)], 'blue')
    y = weeks(y + 4, 'FYP 2')
    y = phase(y, 'Phase 4: Core development', 1, 7, [('Train the AI engine', 1, 4), ('Build frontend and backend', 2, 6), ('Submit the FYP 2 progress report', 5, 6), ('Give the progress presentation', 7, 7)], 'green')
    y = phase(y, 'Phase 5: Testing and finalization', 8, 14, [('Integrate WebRTC', 8, 9), ('Tune the performance', 10, 12), ('Write the article', 11, 13), ('Submit the final report', 14, 14)], 'lavender')
    f.h = int(y)
    f.save()


def context():
    rows_c = [('in', 'Sign-in details'), ('out', 'Verification'), ('in', 'Profile and schedule'), ('out', 'Triage queue and alerts'), ('in', 'Case decisions'), ('out', 'Client record'),
              ('in', 'Learning material'), ('out', 'Notifications'), ('in', 'Progress entries and safety plan'), ('out', 'Session feedback'), ('in', 'Session answers'), ('in', 'Messages'), ('out', 'Messages')]
    rows_a = [('in', 'Sign-in details'), ('out', 'Verification'), ('in', 'Account changes'), ('out', 'System health and logs'), ('in', 'Incident records and material'), ('out', 'Feedback reports')]
    rows_l = [('in', 'Registration and sign-in details'), ('out', 'Verification'), ('in', 'Assessments'), ('out', 'Results in plain words'), ('out', 'Progress and safety plan'), ('in', 'Booking requests'),
              ('out', 'Counselor and session details'), ('in', 'Rating and feedback'), ('out', 'Learning material'), ('out', 'Notifications'), ('in', 'Messages'), ('out', 'Messages')]
    p = 25; H1, H2 = p * 13 + 14, p * 6 + 14
    f = Fig('fig4_17_context_diagram', 760, 14 + H1 + 22 + H2)
    top = 6; full = H1 + 22 + H2
    f.shape(f'<rect x="330" y="{top}" width="100" height="{full}" rx="10" fill="{STYLES["lavender"][0]}" stroke="{STYLES["lavender"][1]}" stroke-width="2"/>'
            f'<path d="M330,{top + 40} H430" stroke="{STYLES["lavender"][1]}" stroke-width="2"/>')
    f.text(380, top + 20, '0', 15, True); f.text(380, top + full / 2 + 20, ['MindVision'], 15, True)
    def ent(x, y, h, name): f.box(x, y, 96, h, name, style='green', size=13.5, r=2)
    ent(4, top, H1, 'Counselor'); ent(4, top + H1 + 22, H2, 'Administrator')
    h3 = p * 12 + 14; y3 = top + (full - h3) / 2; ent(660, y3, h3, 'Client')
    for rows, y0 in ((rows_c, top), (rows_a, top + H1 + 22)):
        for i, (d, t) in enumerate(rows):
            y = y0 + 7 + p * i + p / 2; f.line([(100, y), (328, y)] if d == 'in' else [(330, y), (102, y)], t, size=12.5)
    for i, (d, t) in enumerate(rows_l):
        y = y3 + 7 + p * i + p / 2; f.line([(660, y), (432, y)] if d == 'in' else [(430, y), (658, y)], t, size=12.5)
    f.save()


def dfd():
    C, K, A = 'Client', 'Counselor', 'Administrator'
    M = [('1', ['User', 'Authentication'], [(C, 'Registration, sign-in, code', 'Verification'), (K, 'Sign-in details', 'Verification'), (A, 'Sign-in, account changes', 'Verification')], [('D1', 'User', 'Accounts, changes', 'Account data')]),
         ('2', ['Clinical', 'Assessment'], [(C, 'Answers, journals', 'Results in plain words')], [('D2', 'ClinicalAssessment', 'Answers, scores', 'Past assessments'), ('D3', 'AIRiskProfile', 'Risk tier', None)]),
         ('3', ['AI Profiling', 'Engine'], [(K, None, 'Type profile of a journal')], [('D2', 'ClinicalAssessment', None, 'New journal'), ('D3', 'AIRiskProfile', 'Type profile', None)]),
         ('4', ['Counselor', 'Triage'], [(K, 'Acceptance, confirmed type, level', 'Triage queue')], [('D3', 'AIRiskProfile', None, 'Profile, level'), ('D4', 'TriageRecord', 'Decisions, notes', 'Cases, history'), ('D1', 'User', 'Risk level', None)]),
         ('5', ['Client', 'Progress'], [(K, 'Progress entries, safety plan', None), (C, None, 'Charts, safety plan')], [('D5', 'ClinicalProgress', 'Entries, plan', 'Entries, plan'), ('D2', 'ClinicalAssessment', None, 'Scores')]),
         ('6', ['AI Appointment', 'Matching'], [(C, 'Booking request', 'Session details'), (K, 'Hours, leave, answers', 'Session requests')], [('D1', 'User', None, 'Risk level, profiles'), ('D6', 'Appointment', 'Sessions, hours', 'Sessions, hours')]),
         ('7', ['Secure Consultation', 'Chat'], [(C, 'Messages', 'Messages'), (K, 'Messages', 'Messages')], [('D7', 'Chat', 'Encrypted message', 'Past messages')]),
         ('8', ['Automated Resource', 'Library'], [(K, 'Learning material', None), (A, 'Learning material', None), (C, None, 'Suggested resources')], [('D8', 'ResourceLibrary', 'Resources', 'Resources')]),
         ('9', ['Feedback'], [(C, 'Rating, comment', None), (K, None, 'Feedback on own sessions'), (A, None, 'All feedback')], [('D6', 'Appointment', None, 'Session details'), ('D9', 'Feedback', 'Rating, comment', 'Past feedback')]),
         ('10', ['Notification'], [(C, None, 'Notifications, reminders'), (K, None, 'Alerts, reminders')], [('D4', 'TriageRecord', None, 'Case events'), ('D6', 'Appointment', None, 'Session events'), ('D10', 'Notification', 'Notifications', 'Notifications')]),
         ('11', ['System Incident'], [(A, 'Incident records', 'Health, logs, access list')], [('D11', 'System logs', 'Checks, incidents', 'Past logs')])]
    def need(side): return sum(38 if a and b else 26 for _, a, b in side) + 6 * (len(side) - 1)
    f = Fig('fig4_18_dfd_level1', 860, 100); y = 6
    PX, PW = 372, 150
    for num, name, ents, stores in M:
        st = [(s[0:2], s[2], s[3]) for s in stores]
        h = max(need(ents), need(st), 22 + 17 * len(name) + 10)
        fl, ed = STYLES['lavender']
        f.shape(f'<rect x="{PX}" y="{y}" width="{PW}" height="{h}" rx="7" fill="{fl}" stroke="{ed}" stroke-width="1.8"/><path d="M{PX},{y + 20} H{PX + PW}" stroke="{ed}" stroke-width="1.4"/>')
        f.text(PX + PW / 2, y + 10.5, num, 12.5, True); f.text(PX + PW / 2, y + 20 + (h - 20) / 2, name, 13, True)
        yy = y + (h - need(ents)) / 2
        for e, a, b in ents:
            hh = 38 if a and b else 26
            f.box(4, yy, 100, hh, e, style='green', size=12.5, r=2)
            for t, d, off in ((a, 'in', 10 if b else 13), (b, 'out', 28 if a else 13)):
                if t: f.line([(104, yy + off), (PX - 2, yy + off)] if d == 'in' else [(PX, yy + off), (106, yy + off)], t, size=12)
            yy += hh + 6
        yy = y + (h - need(st)) / 2
        for (sid, sn), a, b in st:
            hh = 38 if a and b else 26
            f.store(686, yy + (hh - 26) / 2, 170, 26, sid, sn)
            for t, d, off in ((a, 'w', 9 if b else 13), (b, 'r', 29 if a else 13)):
                if not t: continue
                if a and b:      # two flows: they meet the store at its upper and lower part
                    o2 = 10 if d == 'w' else 28
                    f.line([(PX + PW, yy + o2), (684, yy + o2)] if d == 'w' else [(686, yy + o2), (PX + PW + 2, yy + o2)], t, size=12)
                else:
                    f.line([(PX + PW, yy + off), (684, yy + off)] if d == 'w' else [(686, yy + off), (PX + PW + 2, yy + off)], t, size=12)
            yy += hh + 6
        y += h + 13
    f.h = int(y - 7)
    f.save()


def usecase():
    P, H = 48, 24; rows = 11; top = 40
    f = Fig('fig4_use_case', 760, top + P * rows + 14)
    def yy(r): return top + P * (r - 1) + P / 2
    f.back.append(f'<rect x="112" y="6" width="536" height="{f.h - 12}" rx="8" fill="#fff" stroke="#BDBDBD" stroke-width="1.6"/>')
    f.text(380, 22, 'MindVision', 14.5, True)
    LX, MX, RX, W = 126, 298, 470, 164
    def uc(col, r, t, style='lavender'): f.oval({'L': LX, 'M': MX, 'R': RX}[col], yy(r) - 20.5, W, 41, t, style, 11.5)
    grey = '#7C7C86'
    shared = {1: ['Chat or hold a video call'], 2: ['Book, move or cancel', 'a session'], 7: ['Sign in or reset', 'the password'], 8: ['Read notifications']}
    for r, t in shared.items(): uc('M', r, t, 'blue')
    left = {3: ['Complete PHQ-9, GAD-7', 'or DASS-21'], 4: 'Write a journal', 5: ['Rate a session'], 6: ['Change the counselor'], 9: ['Read progress, journals', 'and safety plan'], 10: ['Get help now (helplines)'], 11: ['Register an account']}
    right = {3: ['Accept a case'], 4: ['Validate the case', '(Phase 2)'], 5: ['Record progress and', 'safety plan'], 6: ['Set working hours', 'and leave'], 9: ['Add learning material'], 10: ['Manage accounts'], 11: ['Monitor health, feedback', 'and record access']}
    for r, t in left.items(): uc('L', r, t, 'green')
    for r, t in right.items(): uc('R', r, t, 'yellow' if r < 10 else 'grey')
    uc('M', 3.5, ['Screen the result and', 'open a triage case'], 'red')
    f.line([(LX + W, yy(3)), (MX + 12, yy(3.5) - 8)], dash=True); f.line([(LX + W, yy(4)), (MX + 12, yy(3.5) + 8)], dash=True)
    f.text(MX + W / 2, yy(3.5) + 28, '«include»', 11.5, italic=True)
    # client: one trunk with a branch per use case
    f.actor(46, yy(6) - 48, 'Client'); f.line([(68, yy(6) - 16), (90, yy(6) - 16)], head=False)
    f.line([(90, yy(1)), (90, yy(11))], head=False)
    for r in list(left) + list(shared): f.line([(90, yy(r)), (LX if r in left else MX, yy(r))], head=False)
    f.actor(712, yy(4) - 48, 'Counselor'); f.line([(690, yy(4) - 16), (672, yy(4) - 16)], head=False); f.line([(672, yy(1)), (672, yy(9) - 5)], head=False)
    for r in list(shared) + [3, 4, 5, 6]: f.line([(672, yy(r) - (5 if r in (7, 8) else 0)), (MX + W - (4 if r in (7, 8) else 0) if r in shared else RX + W, yy(r) - (5 if r in (7, 8) else 0))], head=False)
    f.line([(672, yy(9) - 5), (RX + W - 4, yy(9) - 5)], head=False)
    f.actor(712, yy(10) - 48, 'Administrator'); f.line([(690, yy(10) - 16), (660, yy(10) - 16)], head=False, color=grey); f.line([(660, yy(7) + 5), (660, yy(11))], head=False, color=grey)
    for r in (7, 8): f.line([(660, yy(r) + 5), (MX + W - 4, yy(r) + 5)], head=False, color=grey)
    for r in (9, 10, 11): f.line([(660, yy(r) + (5 if r == 9 else 0)), (RX + W - (4 if r == 9 else 0), yy(r) + (5 if r == 9 else 0))], head=False, color=grey)
    f.save()


def systemflow():
    f = Fig('fig4_system_flow', 760, 676)
    for x, w, t, c in ((2, 236, 'Client', 'green'), (246, 262, 'MindVision', 'lavender'), (516, 242, 'Counselor', 'yellow')):
        f.back.append(f'<rect x="{x}" y="2" width="{w}" height="672" rx="8" fill="{STYLES[c][0]}" fill-opacity="0.35" stroke="{STYLES[c][1]}" stroke-width="1.2"/>')
        f.text(x + w / 2, 18, t, 14, True)
    c1, c2, c3 = 120, 377, 637
    f.box(20, 36, 200, 50, 'Register and sign in', ['code sent by email'], 'green', 12)
    f.box(20, 122, 200, 58, 'Answer or write', ['PHQ-9, GAD-7, DASS-21', 'or a journal'], 'green', 12)
    f.box(262, 122, 230, 58, 'Score or analyze the entry', ['questionnaire bands; type', 'probabilities and wording rules'], 'lavender', 12)
    f.diamond(292, 214, 170, 88, ['Needs a', 'counselor?'], size=13)
    f.box(20, 229, 200, 58, 'Read the result', ['plain words, suggested resources,', 'helplines when needed'], 'green', 12)
    f.box(534, 229, 206, 58, 'No case', ['entry stays on the', "client's record"], 'grey', 12)
    f.box(262, 336, 230, 58, 'Open a Phase 1 case', ['queue in order of risk; alert', 'in the app and by email'], 'lavender', 12)
    f.box(534, 336, 206, 58, 'Accept the case', ['client joins the caseload'], 'yellow', 12)
    f.box(20, 428, 200, 58, 'Consult', ['chat, video call or', 'booked session'], 'green', 12)
    f.box(534, 428, 206, 58, 'Consult', ['chat, video call or', 'booked session'], 'yellow', 12)
    f.box(534, 520, 206, 58, 'Validate (Phase 2)', ['confirm the type and the level'], 'yellow', 12)
    f.box(262, 520, 230, 58, 'Update the record', ['risk level, triage history,', 'notifications'], 'lavender', 12)
    f.box(534, 608, 206, 58, 'Plan the care', ['progress entries, safety plan,', 'next session; archive the case'], 'yellow', 12)
    f.box(20, 608, 200, 58, 'Follow the progress', ['charts, safety plan;', 'rate the session'], 'green', 12)
    f.line([(c1, 86), (c1, 120)]); f.line([(220, 151), (260, 151)]); f.line([(c2, 180), (c2, 212)])
    f.line([(276, 180), (276, 258), (222, 258)])
    f.line([(462, 258), (532, 258)], 'No', (497, 258)); f.line([(c2, 302), (c2, 334)], 'Yes', (c2, 315))
    f.line([(492, 365), (532, 365)]); f.line([(c3, 394), (c3, 426)]); f.line([(532, 457), (222, 457)], 'encrypted chat, WebRTC video', both=True)
    f.line([(c3, 486), (c3, 518)]); f.line([(534, 549), (494, 549)]); f.line([(c3, 578), (c3, 606)]); f.line([(534, 637), (222, 637)], 'entries, safety plan, session')
    f.line([(20, 637), (10, 637), (10, 151), (18, 151)])
    f.save()


def signin():
    f = Fig('fig5_signin_flow', 760, 458)
    def row(y, title): f.text(4, y, title, 13.5, True, 'start', '#333')
    row(10, 'Registration (clients only); nothing is saved before the last step')
    f.box(4, 24, 168, 92, 'Account details', ['name, email address,', 'password typed twice;', '8 characters or more'], 'green', 12)
    f.box(200, 24, 168, 92, 'Code by email', ['6 digits, only a hash kept', 'in memory; 15 minutes,', '5 wrong entries at most'], 'yellow', 12)
    f.box(396, 24, 168, 92, 'Background questions', ['age group, gender and', 'employment status;', 'each can be skipped'], 'green', 12)
    f.box(592, 24, 164, 92, 'Account saved', ['User, Client and welcome', 'message in one', 'transaction; signed in'], 'lavender', 12)
    row(144, 'Sign-in (all roles)')
    f.box(4, 158, 168, 92, 'Sign-in form', ['email address', 'and password'], 'green', 12)
    f.box(200, 158, 168, 92, 'Attempt limit', ['5 failures per account or', '20 per IP address in 15', 'minutes: HTTP 429'], 'yellow', 12)
    f.box(396, 158, 168, 92, 'Password and account', ['matches the stored hash;', 'account active and', 'email verified'], 'yellow', 12)
    f.box(592, 158, 164, 92, 'Session starts', ['signed cookie with the', 'token version; dashboard', 'of the role'], 'green', 12)
    row(278, 'Forgotten password (all roles)')
    f.box(4, 292, 168, 92, 'Email address', ['same reply whether or', 'not it has an account'], 'green', 12)
    f.box(200, 292, 168, 92, 'Reset code by email', ['only to an active account;', 'same limits as the', 'verification code'], 'yellow', 12)
    f.box(396, 292, 168, 92, 'New password', ['typed twice, accepted', 'only with a valid code'], 'lavender', 12)
    f.box(592, 292, 164, 92, 'Token version + 1', ['every other session', 'of the account ends'], 'red', 12)
    for y in (70, 204, 338):
        for a, b in ((172, 198), (368, 394), (564, 590)): f.line([(a, y), (b, y)])
    f.box(4, 406, 752, 46, 'Every later request checks the account status, the token version and the role again.', [], 'grey', 13)
    f.save()


def booking():
    f = Fig('fig5_booking_flow', 760, 552)
    f.box(4, 6, 230, 74, 'Client asks for a session', ['Book a session or Find a specialist:', 'date, free time, meeting type'], 'green', 12)
    f.box(526, 6, 230, 74, 'Counselor offers a session', ['only to clients in the caseload;', 'any time, meeting type'], 'yellow', 12)
    f.diamond(4, 112, 230, 92, ['Within working hours', 'and not on leave?'], size=12)
    f.diamond(285, 112, 190, 92, ['Time free for', 'both?'], size=12.5)
    f.box(286, 6, 188, 60, 'Refused with the reason', ['HTTP 409; choose another time'], 'red', 12)
    f.line([(119, 80), (119, 110)]); f.line([(234, 158), (283, 158)], 'Yes')
    f.line([(179, 134), (258, 134), (258, 40), (284, 40)], 'No', (258, 88))
    f.line([(380, 112), (380, 68)], 'No')
    f.line([(641, 80), (641, 158), (477, 158)])
    f.text(640, 176, 'rows locked during the check', 11.5, italic=True, color='#555')
    f.box(70, 244, 230, 58, 'Pending Counselor', ['waits for the counselor'], 'lavender', 12)
    f.box(460, 244, 230, 58, 'Pending Client', ['waits for the client'], 'lavender', 12)
    f.line([(340, 185), (340, 222), (185, 222), (185, 242)], 'client asked', (262, 222)); f.line([(420, 185), (420, 222), (575, 222), (575, 242)], 'counselor offered', (498, 222))
    f.box(4, 350, 190, 62, 'Declined or Expired', ['by the counselor, or no', 'answer before the start time'], 'grey', 12)
    f.box(566, 350, 190, 62, 'Declined or Expired', ['by the client, or no', 'answer before the start time'], 'grey', 12)
    f.box(250, 350, 260, 62, 'Scheduled', ['clash check again on acceptance;', 'reminders a day and an hour before'], 'green', 12)
    f.line([(110, 302), (110, 348)], 'no', (110, 322)); f.line([(650, 302), (650, 348)], 'no', (650, 322))
    f.line([(270, 302), (270, 348)], 'accepted', (270, 322)); f.line([(490, 302), (490, 348)], 'accepted', (490, 322))
    f.line([(380, 350), (380, 273), (302, 273)]); f.line([(380, 273), (458, 273)]); f.text(380, 314, ['new time', 'proposed'], 12, color='#444', back='#fff')
    f.box(250, 444, 260, 46, 'Session takes place', ['video call, chat or in person'], 'lavender', 12); f.line([(380, 412), (380, 442)])
    f.box(566, 444, 190, 46, 'Cancelled', ['before the start, by either side'], 'grey', 12); f.line([(510, 396), (538, 396), (538, 467), (564, 467)])
    f.box(4, 502, 230, 46, 'Completed', ['client can rate the session'], 'green', 12); f.box(526, 502, 230, 46, 'No-show', ['client is asked to book again'], 'grey', 12)
    f.line([(340, 490), (340, 525), (236, 525)]); f.line([(420, 490), (420, 525), (524, 525)])
    f.text(380, 540, 'closed by the counselor after the start', 11.5, italic=True, color='#555', back='#fff')
    f.save()


def emailflow():
    f = Fig('fig5_email_flow', 760, 366)
    f.box(4, 34, 172, 80, 'Triage alert', ['a Moderate or Severe', 'case opens or is raised'], 'red', 12)
    f.box(4, 134, 172, 80, 'Repeated alert', ['Severe case not taken up:', 'after 30 min, 2, 6 and 24', 'hours, then daily'], 'red', 12)
    f.box(4, 234, 172, 80, 'Session reminder', ['about a day and an hour', 'before an agreed session'], 'green', 12)
    f.box(236, 34, 150, 80, 'Notification', ['bell in the app,', 'checked every 30 s'], 'lavender', 12)
    f.box(236, 164, 150, 120, 'EmailOutbox', ['saved in the same', 'transaction; a unique', 'key stops duplicates'], 'blue', 12)
    f.box(426, 164, 150, 120, 'Worker', ['every 20 seconds;', 'a database lock lets', 'one process do it'], 'yellow', 12)
    f.box(616, 164, 140, 120, 'Mail server', ['level or session time', 'only; no client name,', 'no reason'], 'green', 12)
    for y in (74, 174, 274): f.line([(176, y), (206, y)], head=False)
    f.line([(206, 74), (206, 274)], head=False); f.line([(206, 74), (234, 74)]); f.line([(206, 224), (234, 224)])
    f.line([(386, 224), (424, 224)]); f.line([(576, 224), (614, 224)])
    f.line([(686, 164), (686, 126), (501, 126), (501, 162)], ['refused: tried again after', '1, 5, 15, 60 and 240 minutes'], (594, 126))
    f.line([(501, 284), (501, 350), (90, 350), (90, 316)], 'the worker finds the reminders and repeated alerts that are due', (296, 350))
    f.save()


for fn in (project1, project2, gantt, context, dfd, usecase, systemflow, signin, booking, emailflow):
    fn()
