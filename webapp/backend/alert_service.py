"""
Alerts that leave the app: emails to counselors about triage cases, session reminders, and a second alert when a
Severe case has waited too long (since 25 Dec 2026).

An email is written to EmailOutbox in the same transaction as the event it reports, so a case is never saved without
its alert and a client's request never waits for the mail server. The alert worker (run_forever, started by app.py)
then, every WORKER_INTERVAL_SECONDS:
  1. reminds client and counselor of an agreed session, about a day and an hour before it (send_session_reminders);
  2. moves cases that are waiting for a counselor on leave to the shared intake queue (release_cases_on_leave);
  3. alerts again about a Severe case nobody has picked up (alert_waiting_cases);
  4. sends the emails that are due and tries failed ones again later (deliver_due_emails).
A MySQL lock lets only one server process per database do this work, and mail_key stops the same alert from being
written twice, so restarting the server or running a second one sends nothing again.

Emails name no client and never say why a case was opened: email is not private enough for that. They give the level,
or a session's time and how it is held. There is no SMS, because that needs a paid gateway.
"""
import logging
import time
from datetime import datetime, timedelta

from backend import mail_service
from modules.common import (
    get_db, notify, counselors_to_alert, admins_to_alert, log_triage_event, DEFAULT_MEETING_TYPE, MEETING_TYPES
)

logger = logging.getLogger('MindVision.Alerts')

WORKER_INTERVAL_SECONDS = 20
# Waits before each new try of an email the mail server refused; after the last one it is given up ('Failed')
MAIL_RETRY_MINUTES = (1, 5, 15, 60, 240)
# A triage email that could not be sent within this time is no longer sent: the case has moved on
TRIAGE_EMAIL_VALID = timedelta(hours=24)
# Reminders of an agreed session: sent once at most this long before the start, and not later than the second value
REMINDERS = (
    ('day', timedelta(hours=24), timedelta(hours=12)),
    ('hour', timedelta(hours=1), timedelta(0)),
)
# Hours after which a Severe case nobody has picked up is alerted again; after the last one, once every day
WAITING_ALERT_HOURS = (0.5, 2, 6, 24)


def queue_email(cur, user_id, subject, body, key=None, expires_at=None):
    """Adds an email to the outbox within the caller's transaction. False if one with this key was already written."""
    cur.execute("""
        INSERT IGNORE INTO EmailOutbox (user_id, mail_key, mail_subject, mail_body, mail_expires_at)
        VALUES (%s, %s, %s, %s, %s)
    """, (user_id, key, subject, body, expires_at))
    return cur.rowcount == 1


def queue_triage_email(cur, user_id, triage_id, level, shared, to_admin=False):
    """
    The email beside a triage notification. A client who writes several times in an hour causes one email per
    counselor, case and level; the notification in the app appears every time.
    """
    if to_admin:
        body = (f'A client case rated {level} is waiting in the shared intake queue and no counselor can take it today. '
                'Please ask a counselor to accept it.')
    elif shared:
        body = (f'A client case rated {level} is waiting in the shared intake queue. '
                'The first counselor who accepts it takes the case.')
    else:
        body = f'One of your clients has a new result rated {level}. Please open the case in your triage queue.'
    now = datetime.now()
    return queue_email(cur, user_id, f'{level} case waiting for review' if shared else f'{level} result from your client',
                       body, key=f'triage-{triage_id}-{level}-{now:%Y%m%d%H}-{user_id}', expires_at=now + TRIAGE_EMAIL_VALID)


def alert_case(cur, client_id, counselor_id, triage_id, level, title, message):
    """
    Tells the counselors who can act on a case, in the app and by email: its own counselor, or for a case nobody owns
    every counselor who can take it today. Part of the caller's transaction, so it is saved together with the case.
    If no counselor can take the case, the administrators are told instead. A level below Moderate is not emailed.
    Returns the number of counselors notified.
    """
    by_email = level in ('Moderate', 'Severe')
    if counselor_id:
        cur.execute("SELECT user_id FROM Counselor WHERE counselor_id = %s", (counselor_id,))
        recipients = [row['user_id'] for row in cur.fetchall()]
    else:
        recipients = [row['user_id'] for row in counselors_to_alert(cur, client_id)]
    for user_id in recipients:
        notify(cur, user_id, title, message, 'Triage')
        if by_email:
            queue_triage_email(cur, user_id, triage_id, level, shared=not counselor_id)
    if not recipients:
        for user_id in admins_to_alert(cur):
            notify(cur, user_id, f'No counselor available for a {level} case',
                   f'A {level} case is waiting in the shared intake queue and no counselor can take it today. '
                   'Please ask a counselor to accept it.', 'Triage')
            if by_email:
                queue_triage_email(cur, user_id, triage_id, level, shared=True, to_admin=True)
    return len(recipients)


# ---------------------------------------------------------------- session reminders

def send_session_reminders(cur, now):
    """Writes the reminders that are due, in the app and by email, once per session time. Returns how many."""
    cur.execute("""
        SELECT a.appoint_id, a.appoint_type, TIMESTAMP(a.appoint_date, a.appoint_start_time) AS starts,
               cu.user_id AS client_user, nu.user_id AS counselor_user
        FROM Appointment a
        JOIN Client c ON c.client_id = a.client_id JOIN User cu ON cu.user_id = c.user_id
        JOIN Counselor n ON n.counselor_id = a.counselor_id JOIN User nu ON nu.user_id = n.user_id
        WHERE a.appoint_status IN ('Scheduled', 'Confirmed') AND a.appoint_start_time IS NOT NULL
          AND TIMESTAMP(a.appoint_date, a.appoint_start_time) > %s
          AND TIMESTAMP(a.appoint_date, a.appoint_start_time) <= %s
          AND IFNULL(cu.user_account_status, 'Active') = 'Active' AND IFNULL(nu.user_account_status, 'Active') = 'Active'
    """, (now, now + REMINDERS[0][1]))
    written = 0
    for row in cur.fetchall():
        starts = row['starts']
        kind = row['appoint_type'] if row['appoint_type'] in MEETING_TYPES else DEFAULT_MEETING_TYPE
        for name, longest, shortest in REMINDERS:
            if not shortest < starts - now <= longest:
                continue
            when = f'{starts:%a %d %b %Y} at {starts:%H:%M}'
            how = {'Video call': 'by video call', 'Chat': 'by chat', 'In person': 'in person'}[kind]
            for user_id, page in ((row['client_user'], 'overview'), (row['counselor_user'], 'dashboard')):
                text = f'You have a session on {when}, {how}. '
                if name == 'hour' and kind != 'In person':
                    text += f'The join button on your {page} opens 10 minutes before the start.'
                else:
                    text += f'If you cannot make it, move or cancel it from your {page} before it starts.'
                key = f"session-{row['appoint_id']}-{starts:%Y%m%d%H%M}-{name}-{user_id}"
                if queue_email(cur, user_id, f'Session reminder: {when}', text, key=key, expires_at=starts):
                    notify(cur, user_id, 'Session reminder', text, 'Reminder', row['appoint_id'])
                    written += 1
    return written


# ---------------------------------------------------------------- cases nobody has picked up

# When a case began to wait: the latest time it was opened, raised or given to another counselor
_WAITING_SINCE_SQL = """
    COALESCE((SELECT MAX(h.history_created_at) FROM TriageHistory h
              WHERE h.triage_id = t.triage_id
                AND h.history_action IN ('Phase 1 opened', 'Phase 1 priority raised', 'Counselor changed')),
             t.triage_reviewed_at)
"""


def _counselor_has_answered(cur, case, now):
    """
    Has the counselor a case was routed to done something about it since it began to wait: written to the client,
    called them, added a progress note, or have a session with them that has taken place or starts within a day?
    """
    cur.execute("""
        SELECT 1 FROM Chat
        WHERE user_id = %s AND counselor_id = %s AND chat_sent_at >= %s
          AND (chat_role = 'Counselor' OR chat_type = 'Video call')
        UNION
        SELECT 1 FROM ClinicalProgress WHERE client_id = %s AND counselor_id = %s AND cp_time >= %s
        UNION
        SELECT 1 FROM Appointment
        WHERE client_id = %s AND counselor_id = %s
          AND appoint_status IN ('Pending Client', 'Scheduled', 'Confirmed', 'Completed')
          AND TIMESTAMP(appoint_date, COALESCE(appoint_end_time, ADDTIME(appoint_start_time, '00:50:00'), '23:59:59')) >= %s
          AND TIMESTAMP(appoint_date, COALESCE(appoint_start_time, '00:00:00')) <= %s
        LIMIT 1
    """, (case['client_user'], case['counselor_id'], case['since'],
          case['client_id'], case['counselor_id'], case['since'],
          case['client_id'], case['counselor_id'], case['since'], now + timedelta(hours=24)))
    return cur.fetchone() is not None


def release_cases_on_leave(conn, now):
    """
    A case that was routed to a client's own counselor who is on leave today, and who has not contacted the client, goes
    to the shared intake queue instead of waiting until they are back. A case the counselor accepted stays with them.
    Returns the number of cases moved.
    """
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT t.triage_id, t.client_id, t.counselor_id, c.user_id AS client_user, {_WAITING_SINCE_SQL} AS since,
                   (SELECT MAX(lv.leave_end_date) FROM CounselorLeave lv WHERE lv.counselor_id = t.counselor_id
                      AND CURDATE() BETWEEN lv.leave_start_date AND lv.leave_end_date) AS away_until
            FROM TriageRecord t
            JOIN Client c ON c.client_id = t.client_id JOIN User u ON u.user_id = c.user_id
            WHERE t.triage_status IN ('Pending', 'Pending Validation') AND t.counselor_id IS NOT NULL
              AND IFNULL(u.user_account_status, 'Active') = 'Active'
            HAVING away_until IS NOT NULL
        """)
        moved = 0
        for case in cur.fetchall():
            if case['since'] and _counselor_has_answered(cur, case, now):
                continue
            # Locked in the same order as a new result (client, then case), and looked at again under the lock
            cur.execute("SELECT client_id FROM Client WHERE client_id = %s FOR UPDATE", (case['client_id'],))
            cur.execute("""
                SELECT triage_priority FROM TriageRecord
                WHERE triage_id = %s AND counselor_id = %s AND triage_status IN ('Pending', 'Pending Validation')
                FOR UPDATE
            """, (case['triage_id'], case['counselor_id']))
            row = cur.fetchone()
            if row:
                level = row['triage_priority'] or 'Minimal'
                cur.execute("""
                    UPDATE TriageRecord SET counselor_id = NULL, triage_status = 'Pending Validation', triage_reviewed_at = NOW()
                    WHERE triage_id = %s
                """, (case['triage_id'],))
                log_triage_event(cur, case['client_id'], case['triage_id'], 'Counselor changed', to_level=level,
                                 notes=f"The client's counselor is on leave until {case['away_until']} and had not contacted "
                                       'the client yet; the case is in the shared Phase 1 queue.')
                alert_case(cur, case['client_id'], None, case['triage_id'], level, 'Case waiting in the intake queue',
                           f'A {level} case is waiting in the shared intake queue because its counselor is on leave.')
                moved += 1
            conn.commit()
    return moved


def _waiting_step(waited):
    """The latest alert a case that has waited this long should have caused, in hours, or None if none is due yet."""
    hours = waited.total_seconds() / 3600
    if hours >= 48:
        return int(hours // 24) * 24
    return max((step for step in WAITING_ALERT_HOURS if hours >= step), default=None)


def _in_words(hours):
    if hours < 1:
        return f'{int(hours * 60)} minutes'
    if hours < 24:
        return f'{int(hours)} hours'
    return '1 day' if hours == 24 else f'{int(hours // 24)} days'


def alert_waiting_cases(cur, now):
    """
    A Severe Phase 1 case that nobody has picked up is alerted again after WAITING_ALERT_HOURS and then daily: a case in
    the shared queue to every counselor who can take it, a case routed to a client's own counselor who has not answered
    to that counselor, and both to the administrators. Accepting the case (or answering the client) ends the alerts.
    Returns the number of people alerted.
    """
    cur.execute(f"""
        SELECT t.triage_id, t.client_id, t.counselor_id, c.user_id AS client_user, n.user_id AS counselor_user,
               {_WAITING_SINCE_SQL} AS since
        FROM TriageRecord t
        JOIN Client c ON c.client_id = t.client_id JOIN User u ON u.user_id = c.user_id
        LEFT JOIN Counselor n ON n.counselor_id = t.counselor_id
        WHERE t.triage_status IN ('Pending', 'Pending Validation') AND t.triage_priority = 'Severe'
          AND IFNULL(u.user_account_status, 'Active') = 'Active'
    """)
    alerted = 0
    for case in cur.fetchall():
        step = _waiting_step(now - case['since']) if case['since'] else None
        if step is None or (case['counselor_id'] and _counselor_has_answered(cur, case, now)):
            continue
        waited = _in_words(step)
        if case['counselor_id']:
            own = (f'One of your clients has had a Severe result for {waited} and has not been contacted yet. '
                   'Please open the case in your triage queue.')
            admin = f'A Severe case has waited {waited} for its counselor to contact the client. Please check with the counselor.'
            recipients = [(case['counselor_user'], own)]
        else:
            own = f'A Severe case has waited {waited} in the shared intake queue and no counselor has accepted it yet.'
            admin = own + ' Please ask a counselor to accept it.'
            recipients = [(row['user_id'], own) for row in counselors_to_alert(cur, case['client_id'])]
        for user_id, text in recipients + [(user_id, admin) for user_id in admins_to_alert(cur)]:
            key = f"waiting-{case['triage_id']}-{case['since']:%Y%m%d%H%M%S}-{step:g}h-{user_id}"
            if queue_email(cur, user_id, f'Severe case still waiting ({waited})', text, key=key,
                           expires_at=now + TRIAGE_EMAIL_VALID):
                notify(cur, user_id, 'Severe case still waiting', text, 'Triage')
                alerted += 1
    return alerted


# ---------------------------------------------------------------- sending

def deliver_due_emails(conn, now, limit=20):
    """Sends the emails that are due, one transaction each. Returns {'Sent': n, 'Skipped': n, 'Failed': n, 'Pending': n}."""
    counts = {'Sent': 0, 'Skipped': 0, 'Failed': 0, 'Pending': 0}
    address = mail_service.app_url()
    with conn.cursor() as cur:
        cur.execute("""
            SELECT m.mail_id, m.mail_subject, m.mail_body, m.mail_attempts, m.mail_expires_at,
                   u.user_email, u.user_full_name, IFNULL(u.user_account_status, 'Active') AS account_status
            FROM EmailOutbox m JOIN User u ON u.user_id = m.user_id
            WHERE m.mail_status = 'Pending' AND m.mail_next_try_at <= %s
            ORDER BY m.mail_id LIMIT %s
        """, (now, limit))
        for mail in cur.fetchall():
            status, attempts, error, next_try = 'Sent', mail['mail_attempts'], None, now
            if mail['account_status'] != 'Active' or (mail['mail_expires_at'] and mail['mail_expires_at'] <= now):
                status = 'Skipped'
            else:
                attempts += 1
                text = (f"Hello {mail['user_full_name']},\n\n{mail['mail_body']}\n\nSign in to MindVision{f' at {address}' if address else ''} "
                        "to see the details. For privacy, they are not given in this email.\n\n"
                        "This is an automatic message, so replies are not read.")
                try:
                    mail_service.send_email(mail['user_email'], f"MindVision: {mail['mail_subject']}", text)
                except mail_service.MailError as e:
                    error = str(e)[:255]
                    if attempts > len(MAIL_RETRY_MINUTES):
                        status = 'Failed'
                    else:
                        status, next_try = 'Pending', now + timedelta(minutes=MAIL_RETRY_MINUTES[attempts - 1])
            cur.execute("""
                UPDATE EmailOutbox SET mail_status = %s, mail_attempts = %s, mail_error = %s, mail_next_try_at = %s,
                                       mail_sent_at = %s
                WHERE mail_id = %s
            """, (status, attempts, error, next_try, now if status == 'Sent' else None, mail['mail_id']))
            conn.commit()
            counts[status] += 1
    return counts


def outbox_summary(cur):
    """For the administrator's log: emails sent, waiting and given up, and the latest error."""
    cur.execute("SELECT mail_status, COUNT(*) AS n FROM EmailOutbox GROUP BY mail_status")
    counts = {row['mail_status']: row['n'] for row in cur.fetchall()}
    cur.execute("""SELECT mail_error, mail_next_try_at FROM EmailOutbox
                   WHERE mail_error IS NOT NULL ORDER BY mail_id DESC LIMIT 1""")
    last = cur.fetchone() or {}
    return {'sent': counts.get('Sent', 0), 'waiting': counts.get('Pending', 0), 'failed': counts.get('Failed', 0),
            'last_error': last.get('mail_error'), 'configured': mail_service.is_configured()}


# ---------------------------------------------------------------- the worker

def run_once(now=None):
    """One round of work. Returns what was done, or None when another server process on this database is doing it."""
    now = now or datetime.now()
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT GET_LOCK(CONCAT('mindvision-alerts-', DATABASE()), 0) AS mine")
            if not cur.fetchone()['mine']:
                return None
            try:
                done = {'reminders': send_session_reminders(cur, now)}
                conn.commit()
                done['released'] = release_cases_on_leave(conn, now)
                done['waiting'] = alert_waiting_cases(cur, now)
                conn.commit()
                done['emails'] = deliver_due_emails(conn, now)
                return done
            finally:
                conn.rollback()
                cur.execute("SELECT RELEASE_LOCK(CONCAT('mindvision-alerts-', DATABASE()))")
                cur.fetchone()
    finally:
        conn.close()


def run_forever(sleep=time.sleep):
    """The worker loop. An error (database down, for example) is logged and the next round tries again."""
    logger.info('Alert worker started.')
    while True:
        try:
            run_once()
        except Exception as e:
            logger.exception(f'Alert worker round failed: {e}')
        sleep(WORKER_INTERVAL_SECONDS)
