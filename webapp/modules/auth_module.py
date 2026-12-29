import os
import re
import math
import time
import secrets
import logging
import threading
from collections import deque
import pymysql
from flask import Blueprint, request, jsonify, render_template, redirect, url_for, session
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from modules.common import (
    get_db, login_required, roles_required, check_client_access,
    resolve_assigned_counselor, latest_checkins, release_counselor_clients
)
from backend.crypto_service import migrate_legacy_plaintext_records
from backend.mail_service import kept_in_file, send_email, MailError
from modules.assessment_module import VALID_AGE_GROUPS, VALID_GENDERS, VALID_EMPLOYMENT

logger = logging.getLogger('MindVision.Auth')
auth_bp = Blueprint('auth_module', __name__)

EMAIL_REGEX = re.compile(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$')

# ---- One-time email codes: password reset (hashed in AuthCode) and sign-up (hashed in memory, see _signups) ----
CODE_TTL_MINUTES = 15
CODE_MAX_ATTEMPTS = 5
CODE_RESEND_SECONDS = 60
_CODE_RE = re.compile(r'^\d{6}$')
_IS_PRODUCTION = os.environ.get('FLASK_ENV') == 'production' or os.environ.get('ENVIRONMENT') == 'production'
# New clients must confirm their email before their account is created. Old automated test scripts may set
# MV_SKIP_EMAIL_VERIFICATION=1 to create it straight away; this is ignored in production.
EMAIL_VERIFICATION_REQUIRED = _IS_PRODUCTION or os.environ.get('MV_SKIP_EMAIL_VERIFICATION') != '1'


def _issue_code(cur, user_id, purpose):
    """
    Creates a new 6-digit code (only its hash is stored) and retires older unused ones.
    Returns (code, None), or (None, seconds_to_wait) if a code was sent less than a minute ago.
    """
    cur.execute("""
        SELECT TIMESTAMPDIFF(SECOND, code_created_at, NOW()) AS age FROM AuthCode
        WHERE user_id = %s AND code_purpose = %s ORDER BY auth_code_id DESC LIMIT 1
    """, (user_id, purpose))
    last = cur.fetchone()
    if last and last['age'] is not None and last['age'] < CODE_RESEND_SECONDS:
        return None, CODE_RESEND_SECONDS - int(last['age'])
    cur.execute("""
        UPDATE AuthCode SET code_used_at = NOW()
        WHERE user_id = %s AND code_purpose = %s AND code_used_at IS NULL
    """, (user_id, purpose))
    code = f"{secrets.randbelow(1_000_000):06d}"
    cur.execute("""
        INSERT INTO AuthCode (user_id, code_purpose, code_hash, code_expires_at)
        VALUES (%s, %s, %s, NOW() + INTERVAL %s MINUTE)
    """, (user_id, purpose, generate_password_hash(code, method='pbkdf2:sha256'), CODE_TTL_MINUTES))
    return code, None


def _check_code(cur, user_id, purpose, code):
    """Checks a code against the latest unused one. Returns (ok, error_message). Wrong guesses are counted."""
    cur.execute("""
        SELECT auth_code_id, code_hash, code_attempts, (code_expires_at < NOW()) AS expired
        FROM AuthCode
        WHERE user_id = %s AND code_purpose = %s AND code_used_at IS NULL
        ORDER BY auth_code_id DESC LIMIT 1
        FOR UPDATE
    """, (user_id, purpose))
    row = cur.fetchone()
    if not row or row['expired']:
        return False, 'This code has expired or was replaced. Request a new code.'
    if row['code_attempts'] >= CODE_MAX_ATTEMPTS:
        return False, 'Too many incorrect attempts. Request a new code.'
    if not check_password_hash(row['code_hash'], code):
        cur.execute("UPDATE AuthCode SET code_attempts = code_attempts + 1 WHERE auth_code_id = %s", (row['auth_code_id'],))
        left = CODE_MAX_ATTEMPTS - row['code_attempts'] - 1
        if left <= 0:
            return False, 'Too many incorrect attempts. Request a new code.'
        return False, f"That code is not correct. {left} attempt{'s' if left != 1 else ''} left."
    cur.execute("UPDATE AuthCode SET code_used_at = NOW() WHERE auth_code_id = %s", (row['auth_code_id'],))
    return True, None


def _send_code_email(email, name, code, purpose):
    """Returns True if the email was handed to the mail server (or the dev outbox)."""
    greeting = f"Hello {name}," if name else "Hello,"
    if purpose == 'verify_email':
        subject = 'Your MindVision verification code'
        body = (f"{greeting}\n\nYour MindVision verification code is {code}. It expires in {CODE_TTL_MINUTES} minutes.\n\n"
                "Enter it on the sign-up screen to confirm your email address. If you did not ask for this, ignore "
                "this email: no account is created without the code.\n\nMindVision")
    else:
        subject = 'Your MindVision password reset code'
        body = (f"{greeting}\n\nYour MindVision password reset code is {code}. It expires in {CODE_TTL_MINUTES} minutes.\n\n"
                "If you did not ask to reset your password, ignore this email. Your password stays the same.\n\nMindVision")
    try:
        send_email(email, subject, body)
        return True
    except MailError:
        return False

def _file_note(email):
    """Development only: says that the code is in the outbox file, because no email goes to this address."""
    return ('No email was sent: this server has no mail account, or this is a demo address. '
            'The code is at the end of webapp/dev_mail_outbox.log.') if kept_in_file(email) else ''


# Sign-ups that are not finished. Nothing about them is written to the database: until the last step the server holds
# only the email address, a hash of the code and the times below, in memory (per process), and drops them when they
# expire. The name, phone number, password and answers stay in the browser until complete_registration().
SIGNUP_MINUTES = 60          # from the last code to the last step
_signups = {}                # token kept in the browser's session cookie -> the sign-up
_code_sent_at = {}           # email -> time of its last sign-up code, for the one-a-minute limit
_signup_lock = threading.Lock()


def _signup(email=None):
    """The unfinished sign-up of this browser (and this email, when given), or None. Drops expired ones. Hold the lock."""
    now = time.time()
    for token in [t for t, s in _signups.items() if now - s['sent_at'] > SIGNUP_MINUTES * 60]:
        del _signups[token]
    found = _signups.get(session.get('signup'))
    return found if found and email in (None, found['email']) else None


def _start_signup(email, name=''):
    """
    Emails a new code for this address and remembers the sign-up. Returns (sent, seconds_to_wait): a new code can be
    asked for once a minute per address, from any browser.
    """
    code = f"{secrets.randbelow(1_000_000):06d}"
    code_hash = generate_password_hash(code, method='pbkdf2:sha256')
    now = time.time()
    with _signup_lock:
        mine = _signup()
        for address in [a for a, t in _code_sent_at.items() if now - t >= CODE_RESEND_SECONDS]:
            del _code_sent_at[address]
        if email in _code_sent_at:
            wait = CODE_RESEND_SECONDS - (now - _code_sent_at[email])
            return False, math.ceil(wait)
        if mine:
            del _signups[session['signup']]
        token = secrets.token_urlsafe(24)
        _signups[token] = {'email': email, 'code_hash': code_hash, 'sent_at': now, 'attempts': 0, 'verified': False}
        _code_sent_at[email] = now
        session['signup'] = token
    if _send_code_email(email, name, code, 'verify_email'):
        return True, 0
    with _signup_lock:       # not delivered: a new code can be asked for at once
        _code_sent_at.pop(email, None)
    return False, 0


def _email_taken(user):
    """An account blocks its address, but not a sign-up left unfinished before 29 Dec 2026 (saved, never verified)."""
    return bool(user) and (bool(user['user_email_verified']) or user['user_account_status'] != 'Active')


# Failed-login limiter (in memory, per process): too many failures for one account
# or from one IP address within the window block further attempts until they age out.
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILS_PER_ACCOUNT = 5
LOGIN_MAX_FAILS_PER_IP = 20
_login_failures = {}
_login_lock = threading.Lock()


def _recent_failures(key, now):
    q = _login_failures.get(key)
    if q is None:
        return None
    while q and now - q[0] > LOGIN_WINDOW_SECONDS:
        q.popleft()
    if not q:
        del _login_failures[key]
        return None
    return q


def _login_blocked_seconds(email, ip):
    """Seconds until another attempt is allowed, or 0 if not blocked."""
    now = time.time()
    with _login_lock:
        wait = 0
        for key, limit in ((f'acct:{email}', LOGIN_MAX_FAILS_PER_ACCOUNT), (f'ip:{ip}', LOGIN_MAX_FAILS_PER_IP)):
            q = _recent_failures(key, now)
            if q and len(q) >= limit:
                # Blocked until enough old failures leave the window
                wait = max(wait, q[len(q) - limit] + LOGIN_WINDOW_SECONDS - now)
        return wait


def _record_login_failure(email, ip):
    now = time.time()
    with _login_lock:
        for key in (f'acct:{email}', f'ip:{ip}'):
            _recent_failures(key, now)
            _login_failures.setdefault(key, deque()).append(now)


def _clear_login_failures(email):
    with _login_lock:
        _login_failures.pop(f'acct:{email}', None)


def _assigned_counselor_name(cur, client_id):
    counselor_id = resolve_assigned_counselor(cur, client_id) if client_id else None
    if not counselor_id:
        return 'Not Assigned'
    cur.execute("""
        SELECT u.user_full_name FROM Counselor c JOIN User u ON c.user_id = u.user_id
        WHERE c.counselor_id = %s
    """, (counselor_id,))
    row = cur.fetchone()
    return row['user_full_name'] if row else 'Not Assigned'


@auth_bp.route('/')
def index():
    return render_template('index.html')


@auth_bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        return render_template('login.html', show_demo_accounts=not _IS_PRODUCTION)
    
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    password = data.get('password') or ''
    
    if not email or not password:
        return jsonify({'status': 'error', 'message': 'Email and password are required.'}), 400

    client_ip = request.remote_addr or 'unknown'
    wait = _login_blocked_seconds(email, client_ip)
    if wait > 0:
        minutes = max(1, math.ceil(wait / 60))
        response = jsonify({'status': 'error',
                            'message': f'Too many failed sign-in attempts. Please try again in {minutes} minute{"s" if minutes != 1 else ""}.'})
        response.headers['Retry-After'] = str(math.ceil(wait))
        return response, 429

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM User WHERE user_email = %s", (email,))
            user = cur.fetchone()

        if user and check_password_hash(user['user_password'], password):
            _clear_login_failures(email)
            if user.get('user_account_status') in ['Suspended', 'Deactivated']:
                return jsonify({
                    'status': 'error',
                    'message': f'Account is {user.get("user_account_status")}. Please contact an administrator.'
                }), 403
            if not user.get('user_email_verified', 1):
                # Left unfinished before 29 Dec 2026; since then an account exists only after the last sign-up step
                return jsonify({
                    'status': 'error',
                    'unfinished_signup': True,
                    'message': 'This sign-up was never finished. Create your account again with the same email address.'
                }), 403

            session['user_id'] = user['user_id']
            session['role'] = user['user_role'].lower()
            session['user_role'] = session['role']
            session['user_name'] = user['user_full_name']
            session['session_version'] = user.get('user_token_version') or 1
            
            with conn.cursor() as cur:
                # Update last login
                cur.execute("UPDATE User SET user_last_login = NOW() WHERE user_id = %s", (user['user_id'],))
                conn.commit()

            response_payload = {
                'status': 'success',
                'user_id': user['user_id'],
                'role': session['role'],
                'name': user['user_full_name'],
                'email': user['user_email'],
            }

            with conn.cursor() as cur:
                if session['role'] == 'client':
                    cur.execute("SELECT client_id FROM Client WHERE user_id = %s", (user['user_id'],))
                    client = cur.fetchone()
                    session['client_id'] = client['client_id'] if client else None
                    response_payload['client_id'] = session['client_id']
                    response_payload['redirect'] = '/client_dashboard'
                elif session['role'] == 'counselor':
                    cur.execute("SELECT counselor_id FROM Counselor WHERE user_id = %s", (user['user_id'],))
                    counselor = cur.fetchone()
                    session['counselor_id'] = counselor['counselor_id'] if counselor else None
                    response_payload['counselor_id'] = session['counselor_id']
                    response_payload['redirect'] = '/counselor_dashboard'
                elif session['role'] == 'admin':
                    response_payload['redirect'] = '/admin_dashboard'

            return jsonify(response_payload)

        _record_login_failure(email, client_ip)
        return jsonify({'status': 'error', 'message': 'Invalid email or password.'}), 401
    except Exception as e:
        logger.exception(f"Login error for email={email}: {e}")
        return jsonify({'status': 'error', 'message': 'An internal error occurred during login.'}), 500
    finally:
        conn.close()


@auth_bp.route('/register', methods=['GET', 'POST'])
def register():
    """Step 1 of the sign-up: checks the details and emails a code. Nothing is saved (see complete_registration)."""
    if request.method == 'GET':
        return render_template('register.html')

    details, error = _signup_details(request.get_json(silent=True) or {})
    if error:
        return jsonify({'status': 'error', 'message': error}), 400
    if not EMAIL_VERIFICATION_REQUIRED:      # old test scripts: no code, the account is created at once
        return _create_client_account(details)

    email = details['email']
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_email_verified, user_account_status FROM User WHERE user_email = %s", (email,))
            if _email_taken(cur.fetchone()):
                return jsonify({'status': 'error', 'message': 'An account with this email address already exists.'}), 400
    except Exception as e:
        logger.exception(f"Registration check error: {e}")
        return jsonify({'status': 'error', 'message': 'Registration failed. Please try again.'}), 500
    finally:
        conn.close()

    sent, wait = _start_signup(email, details['name'])
    if wait:
        with _signup_lock:
            mine = _signup(email)
        if not mine:
            return jsonify({'status': 'error', 'message': f'A code was just sent to this address. Try again in {wait} seconds.'}), 429
        sent = True      # same browser, less than a minute later: the code already sent still works
    note = _file_note(email)
    return jsonify({
        'status': 'success',
        'verification_required': True,
        'email': email,
        'email_sent': sent and not note,
        'message': note or (f'We sent a 6-digit code to {email}.' if sent else
                            'The verification email could not be sent. Check the address, or ask for a new code.'),
    })


def _signup_details(data):
    """The checked sign-up fields, as (details, None) or (None, error message)."""
    text = lambda key: (data.get(key) or '').strip()
    details = {'name': text('name'), 'email': text('email').lower(), 'password': data.get('password') or '',
               'phone': text('phone_number'), 'emergency': text('emergency_contact'),
               'gender': data.get('gender') or 'Prefer not to say',
               'age_group': data.get('age_group') or 'Prefer not to say',
               'employment_status': data.get('employment_status') or 'Prefer not to say',
               'answered': bool(data.get('demographics_completed'))}

    if not details['name'] or not details['email'] or not details['password']:
        return None, 'Name, email, and password are required.'
    if not EMAIL_REGEX.match(details['email']):
        return None, 'Invalid email address format.'
    if len(details['password']) < 8:
        return None, 'Password must be at least 8 characters long.'
    # The page sends the password twice to catch typos
    if 'confirm_password' in data and data.get('confirm_password') != details['password']:
        return None, 'The two passwords do not match.'
    if len(details['name']) > 255 or len(details['email']) > 254 or len(details['phone']) > 50 or len(details['emergency']) > 255:
        return None, 'Name, email, phone number or emergency contact is too long.'
    # Same option lists as the demographics step (assessment_module)
    if details['gender'] not in VALID_GENDERS:
        return None, 'Invalid gender option.'
    if details['age_group'] not in VALID_AGE_GROUPS:
        return None, 'Invalid age group option.'
    if details['employment_status'] not in VALID_EMPLOYMENT:
        return None, 'Invalid employment status option.'
    return details, None


def _create_client_account(details):
    """Saves the new client (user, client profile and welcome message in one transaction) and signs them in."""
    # Public self-registration is strictly restricted to Client role to prevent privilege escalation.
    role = 'Client'
    email = details['email']
    demographics = (details['gender'], details['age_group'], details['employment_status'])
    demo_completed = 1 if details['answered'] or any(d != 'Prefer not to say' for d in demographics) else 0
    hashed_password = generate_password_hash(details['password'], method='pbkdf2:sha256')

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT u.user_id, u.user_email_verified, u.user_account_status, c.client_id
                FROM User u LEFT JOIN Client c ON c.user_id = u.user_id WHERE u.user_email = %s FOR UPDATE
            """, (email,))
            old = cur.fetchone()
            if _email_taken(old) or (old and not old['client_id']):
                return jsonify({'status': 'error', 'message': 'An account with this email address already exists.'}), 400
            if old:
                # An unfinished sign-up from before 29 Dec 2026: its old details are replaced
                user_id, client_id = old['user_id'], old['client_id']
                cur.execute("""
                    UPDATE User SET user_full_name = %s, user_password = %s, user_phone_number = %s,
                                    user_email_verified = 1, user_created_at = NOW()
                    WHERE user_id = %s
                """, (details['name'], hashed_password, details['phone'], user_id))
                cur.execute("""
                    UPDATE Client SET client_emergency_contact = %s, client_gender = %s, client_age_group = %s,
                                      client_employment_status = %s, client_demographics_completed = %s
                    WHERE client_id = %s
                """, (details['emergency'], *demographics, demo_completed, client_id))
            else:
                cur.execute("""
                    INSERT INTO User (user_full_name, user_email, user_password, user_phone_number, user_role,
                                      user_account_status, user_email_verified)
                    VALUES (%s, %s, %s, %s, %s, 'Active', 1)
                """, (details['name'], email, hashed_password, details['phone'], role))
                user_id = cur.lastrowid
                cur.execute("""
                    INSERT INTO Client (user_id, client_risk_level, client_emergency_contact, client_gender, client_age_group, client_employment_status, client_demographics_completed)
                    VALUES (%s, 'Minimal', %s, %s, %s, %s, %s)
                """, (user_id, details['emergency'], *demographics, demo_completed))
                client_id = cur.lastrowid
                # Welcome Notification
                cur.execute("""
                    INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                    VALUES (%s, 'Welcome to MindVision', 'Your account has been registered successfully. You can now access your personalized portal.', 'System')
                """, (user_id,))
            cur.execute("SELECT IFNULL(user_token_version, 1) AS v FROM User WHERE user_id = %s", (user_id,))
            version = cur.fetchone()['v']
        conn.commit()
    except pymysql.err.IntegrityError:       # the same address finished in another browser a moment earlier
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'An account with this email address already exists.'}), 400
    except Exception as e:
        conn.rollback()
        logger.exception(f"Registration error for email={email}: {e}")
        return jsonify({'status': 'error', 'message': 'Registration failed. Please verify your input and try again.'}), 500
    finally:
        conn.close()

    # Same session fields as /login
    session.clear()
    session['user_id'] = user_id
    session['role'] = 'client'
    session['user_role'] = 'client'
    session['user_name'] = details['name']
    session['session_version'] = version
    session['client_id'] = client_id
    return jsonify({
        'status': 'success',
        'message': 'Registration successful!',
        'user_id': user_id,
        'client_id': client_id,
        'role': 'client',
        'name': details['name'],
        'redirect': '/client_dashboard',
        'demographics_completed': bool(demo_completed)
    })


SIGNUP_EXPIRED = {'status': 'error', 'restart': True,
                  'message': 'This sign-up has timed out, and nothing was saved. Continue from your details to get a new code.'}


@auth_bp.route('/api/auth/verify_email', methods=['POST'])
def verify_email():
    """Step 2 of the sign-up: checks the emailed code. The account is still not created."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    code = (data.get('code') or '').strip()
    if not email or not _CODE_RE.match(code):
        return jsonify({'status': 'error', 'message': 'Enter the 6-digit code from the email.'}), 400

    with _signup_lock:
        signup = _signup(email)
        if not signup:
            return jsonify(SIGNUP_EXPIRED), 409
        if signup['verified']:
            return jsonify({'status': 'success', 'message': 'Your email is already verified.'})
        error = None
        if time.time() - signup['sent_at'] > CODE_TTL_MINUTES * 60:
            error = 'This code has expired. Request a new code.'
        elif signup['attempts'] >= CODE_MAX_ATTEMPTS:
            error = 'Too many incorrect attempts. Request a new code.'
        elif not check_password_hash(signup['code_hash'], code):
            signup['attempts'] += 1
            left = CODE_MAX_ATTEMPTS - signup['attempts']
            error = (f"That code is not correct. {left} attempt{'s' if left != 1 else ''} left." if left
                     else 'Too many incorrect attempts. Request a new code.')
        else:
            signup['verified'] = True
    if error:
        return jsonify({'status': 'error', 'message': error}), 400
    return jsonify({'status': 'success', 'message': 'Your email is verified.'})


@auth_bp.route('/api/auth/resend_code', methods=['POST'])
def resend_verification_code():
    """A new code for the sign-up this browser has started."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    with _signup_lock:
        signup = _signup(email)
        verified = bool(signup and signup['verified'])
    if not signup:
        return jsonify(SIGNUP_EXPIRED), 409
    if verified:
        return jsonify({'status': 'success', 'message': 'Your email is already verified.'})
    sent, wait = _start_signup(email)
    if wait:
        return jsonify({'status': 'error', 'message': f'You can ask for a new code once a minute. Try again in {wait} seconds.'}), 429
    note = _file_note(email)
    if not sent:
        return jsonify({'status': 'error', 'message': 'The email could not be sent. Please try again.'}), 502
    return jsonify({'status': 'success', 'message': note or f'We sent a new code to {email}. The earlier code no longer works.'})


@auth_bp.route('/api/auth/complete_registration', methods=['POST'])
def complete_registration():
    """Last step of the sign-up: only now is the account saved, with everything the client entered, and signed in."""
    details, error = _signup_details(request.get_json(silent=True) or {})
    if error:
        return jsonify({'status': 'error', 'message': error}), 400
    with _signup_lock:
        signup = _signup(details['email'])
        if not signup or not signup['verified']:
            return jsonify(SIGNUP_EXPIRED), 409
        token = session['signup']
        del _signups[token]                  # a second click cannot create the account twice
    response = _create_client_account(details)
    if isinstance(response, tuple) and response[1] == 500:
        with _signup_lock:
            _signups[token] = signup         # nothing was saved: the client can press Finish again
    return response


@auth_bp.route('/forgot_password')
def forgot_password_page():
    return render_template('forgot_password.html')


@auth_bp.route('/api/auth/forgot_password', methods=['POST'])
def forgot_password():
    """Emails a reset code. The reply is the same whether or not the email has an account."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    if not EMAIL_REGEX.match(email):
        return jsonify({'status': 'error', 'message': 'Enter a valid email address.'}), 400
    reply = {'status': 'success',
             'message': _file_note(email) or f'If {email} has a MindVision account, a 6-digit reset code is on its way. It expires in {CODE_TTL_MINUTES} minutes.'}

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, user_full_name, user_account_status FROM User WHERE user_email = %s", (email,))
            user = cur.fetchone()
            if not user or user['user_account_status'] != 'Active':
                return jsonify(reply)
            code, wait = _issue_code(cur, user['user_id'], 'reset_password')
        conn.commit()
        if code:
            _send_code_email(email, user['user_full_name'], code, 'reset_password')
        return jsonify(reply)
    except Exception as e:
        conn.rollback()
        logger.exception(f"Forgot password error for {email}: {e}")
        return jsonify({'status': 'error', 'message': 'Could not send a reset code. Please try again.'}), 500
    finally:
        conn.close()


@auth_bp.route('/api/auth/reset_password', methods=['POST'])
def reset_password():
    """Sets a new password with the emailed code and signs the account out everywhere else."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    code = (data.get('code') or '').strip()
    new_password = data.get('new_password') or ''
    if not email or not _CODE_RE.match(code):
        return jsonify({'status': 'error', 'message': 'Enter the 6-digit code from the email.'}), 400
    if len(new_password) < 8:
        return jsonify({'status': 'error', 'message': 'The new password must be at least 8 characters long.'}), 400
    if data.get('confirm_password') != new_password:
        return jsonify({'status': 'error', 'message': 'The two passwords do not match.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id, user_account_status FROM User WHERE user_email = %s", (email,))
            user = cur.fetchone()
            if not user or user['user_account_status'] != 'Active':
                return jsonify({'status': 'error', 'message': 'That code is not correct. Request a new code.'}), 400
            ok, error = _check_code(cur, user['user_id'], 'reset_password', code)
            if ok:
                # A new token version signs out every other session and device; a code sent to the
                # mailbox also proves the email address, so the account counts as verified.
                cur.execute("""
                    UPDATE User
                    SET user_password = %s, user_token_version = IFNULL(user_token_version, 1) + 1,
                        user_email_verified = 1, user_updated_at = NOW()
                    WHERE user_id = %s
                """, (generate_password_hash(new_password, method='pbkdf2:sha256'), user['user_id']))
                cur.execute("""
                    INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                    VALUES (%s, 'Password changed', 'Your password was reset with an emailed code. If this was not you, contact an administrator.', 'System')
                """, (user['user_id'],))
        conn.commit()
        if not ok:
            return jsonify({'status': 'error', 'message': error}), 400
        _clear_login_failures(email)
        return jsonify({'status': 'success', 'message': 'Your password has been reset. You can now sign in with the new password.'})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Password reset error for {email}: {e}")
        return jsonify({'status': 'error', 'message': 'Password reset failed. Please try again.'}), 500
    finally:
        conn.close()


@auth_bp.route('/logout', methods=['POST'])
def logout():
    # POST only: with SameSite=Lax cookies another site cannot sign the user out through a link or image
    session.clear()
    return redirect(url_for('auth_module.index'))


@auth_bp.route('/profile')
@login_required
def profile():
    conn = get_db()
    try:
        user_info = {}
        role = session['role']
        user_id = session['user_id']
        
        with conn.cursor() as cur:
            if role == 'client':
                cur.execute("""
                    SELECT u.user_id, u.user_full_name as name, u.user_email as email, u.user_phone_number as phone_number,
                           u.user_role as role, u.user_account_status as status,
                           c.client_id, c.client_emergency_contact as emergency_contact
                    FROM User u
                    JOIN Client c ON u.user_id = c.user_id
                    WHERE u.user_id = %s
                """, (user_id,))
            elif role == 'counselor':
                cur.execute("""
                    SELECT u.user_id, u.user_full_name as name, u.user_email as email, u.user_phone_number as phone_number,
                           u.user_role as role, u.user_account_status as status,
                           c.counselor_specialization, c.counselor_qualification, c.counselor_bio as extra_info 
                    FROM User u 
                    JOIN Counselor c ON u.user_id = c.user_id
                    WHERE u.user_id = %s
                """, (user_id,))
            elif role == 'admin':
                cur.execute("""
                    SELECT user_id, user_full_name as name, user_email as email, user_phone_number as phone_number,
                           user_role as role, user_account_status as status,
                           'System Admin' as extra_info 
                    FROM User WHERE user_id = %s
                """, (user_id,))
                
            row = cur.fetchone()
            if row:
                user_info = dict(row)
                if role == 'client':
                    user_info['assigned_counselor'] = _assigned_counselor_name(cur, user_info.get('client_id'))
        return render_template('profile.html', user=user_info)
    finally:
        conn.close()


@auth_bp.route('/api/profile', methods=['GET'])
@login_required
def api_get_profile():
    requested_id = request.args.get('user_id')
    current_role = session.get('role')
    current_user_id = session.get('user_id')
    
    # Enforce access control: Admins may inspect any profile; clients and counselors only query their own
    if current_role == 'admin' and requested_id:
        user_id = requested_id
    elif requested_id and str(requested_id) != str(current_user_id):
        return jsonify({'status': 'error', 'message': 'Unauthorized: Access restricted to your own profile.'}), 403
    else:
        user_id = current_user_id
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT user_id, user_full_name as name, user_email as email, user_phone_number as phone_number,
                       user_role as role, user_account_status as status,
                       user_created_at, user_last_login
                FROM User WHERE user_id = %s
            """, (user_id,))
            urow = cur.fetchone()
            if not urow:
                return jsonify({'status': 'error', 'message': 'User not found'}), 404
                
            user_info = dict(urow)
            role = (user_info.get('role') or '').lower()
            if role == 'client':
                cur.execute("""
                    SELECT c.client_id, c.client_risk_level as risk_level, c.client_emergency_contact as emergency_contact,
                           c.client_gender as gender
                    FROM Client c
                    WHERE c.user_id = %s
                """, (user_id,))
                crow = cur.fetchone()
                if crow:
                    user_info.update(dict(crow))
                    user_info['assigned_counselor'] = _assigned_counselor_name(cur, crow['client_id'])
                    user_info['latest_checkins'] = latest_checkins(cur, crow['client_id'])
                    if current_role == 'client':
                        # The triage tier is for counselors; clients see their check-ins instead
                        user_info.pop('risk_level', None)
            elif role == 'counselor':
                cur.execute("""
                    SELECT counselor_id, counselor_specialization as specialization, counselor_qualification as qualification,
                           counselor_years_experience as years_experience, counselor_bio as bio, counselor_availability_status as availability
                    FROM Counselor WHERE user_id = %s
                """, (user_id,))
                couns_row = cur.fetchone()
                if couns_row:
                    user_info.update(dict(couns_row))
                    
        return jsonify({'status': 'success', 'user': user_info})
    finally:
        conn.close()


@auth_bp.route('/api/profile/edit', methods=['POST'])
@login_required
def edit_profile():
    data = request.get_json(silent=True) or {}
    current_role = session.get('role')
    current_user_id = session.get('user_id')
    requested_id = data.get('user_id')
    
    # Enforce profile modification ownership
    if current_role == 'admin' and requested_id:
        user_id = requested_id
    elif requested_id and str(requested_id) != str(current_user_id):
        return jsonify({'status': 'error', 'message': 'Unauthorized: You can only edit your own profile.'}), 403
    else:
        user_id = current_user_id
        
    # Only the fields that are sent are changed, so a partial update never blanks other details.
    updates = {}
    if 'name' in data:
        new_name = (data.get('name') or '').strip()
        if not new_name:
            return jsonify({'status': 'error', 'message': 'Name cannot be empty.'}), 400
        if len(new_name) > 255:
            return jsonify({'status': 'error', 'message': 'Name cannot exceed 255 characters.'}), 400
        updates['user_full_name'] = new_name
    if 'email' in data:
        new_email = (data.get('email') or '').strip().lower()
        if not new_email or not EMAIL_REGEX.match(new_email):
            return jsonify({'status': 'error', 'message': 'Invalid email address format.'}), 400
        updates['user_email'] = new_email
    if 'phone_number' in data:
        new_phone = (data.get('phone_number') or '').strip()
        if len(new_phone) > 50:
            return jsonify({'status': 'error', 'message': 'Phone number cannot exceed 50 characters.'}), 400
        updates['user_phone_number'] = new_phone
    has_emergency = 'emergency_contact' in data
    new_emergency = (data.get('emergency_contact') or '').strip()
    if len(new_emergency) > 255:
        return jsonify({'status': 'error', 'message': 'Emergency contact cannot exceed 255 characters.'}), 400
    if not updates and not has_emergency:
        return jsonify({'status': 'error', 'message': 'No profile fields to update.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            # Check unique email conflict
            if 'user_email' in updates:
                cur.execute("SELECT user_id FROM User WHERE user_email = %s AND user_id != %s", (updates['user_email'], user_id))
                if cur.fetchone():
                    return jsonify({'status': 'error', 'message': 'Email address is already in use by another account.'}), 400

            if updates:
                set_sql = ', '.join(f"{col} = %s" for col in updates)
                cur.execute(f"UPDATE User SET {set_sql}, user_updated_at = NOW() WHERE user_id = %s",
                            (*updates.values(), user_id))
            if has_emergency:
                # Emergency contacts exist only on client profiles
                cur.execute("UPDATE Client SET client_emergency_contact = %s WHERE user_id = %s", (new_emergency, user_id))

            if str(user_id) == str(session.get('user_id')) and 'user_full_name' in updates:
                session['user_name'] = updates['user_full_name']

            cur.execute("""
                SELECT user_id, user_full_name as name, user_email as email, user_phone_number as phone_number,
                       user_role as role, user_account_status as status,
                       user_created_at, user_last_login
                FROM User WHERE user_id = %s
            """, (user_id,))
            urow = cur.fetchone()
            user_info = dict(urow) if urow else {}

        conn.commit()
        return jsonify({'status': 'success', 'user': user_info})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error editing profile for user_id={user_id}: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to update profile.'}), 500
    finally:
        conn.close()


@auth_bp.route('/api/user/change_password', methods=['POST'])
@login_required
def change_password():
    data = request.get_json(silent=True) or {}
    user_id = session.get('user_id')
        
    old_pw = data.get('old_password') or ''
    new_pw = data.get('new_password') or ''
    
    if len(new_pw) < 8:
        return jsonify({'status': 'error', 'message': 'New password must be at least 8 characters long.'}), 400
        
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_password, IFNULL(user_token_version, 1) as user_token_version FROM User WHERE user_id = %s", (user_id,))
            row = cur.fetchone()
            if not row or not check_password_hash(row['user_password'], old_pw):
                return jsonify({'status': 'error', 'message': 'Current password does not match.'}), 400
                
            new_hash = generate_password_hash(new_pw, method='pbkdf2:sha256')
            new_token_ver = (row.get('user_token_version') or 1) + 1
            # Increment user_token_version to end every other signed-in session
            cur.execute("""
                UPDATE User 
                SET user_password = %s, user_token_version = %s, user_updated_at = NOW() 
                WHERE user_id = %s
            """, (new_hash, new_token_ver, user_id))
            
            # Keep this session signed in at the new version
            session['session_version'] = new_token_ver

        conn.commit()
        return jsonify({
            'status': 'success',
            'message': 'Password updated successfully. Other active sessions have been revoked.'
        })
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error changing password for user_id={user_id}: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to update password.'}), 500
    finally:
        conn.close()


@auth_bp.route('/api/admin/user/<int:user_id>/status', methods=['POST'])
@roles_required('admin')
def admin_change_user_status(user_id):
    data = request.get_json(silent=True) or {}
    new_status = data.get('status', 'Active')
    if new_status not in ['Active', 'Suspended', 'Deactivated']:
        return jsonify({'status': 'error', 'message': 'Invalid status parameter. Allowed: Active, Suspended, Deactivated.'}), 400
        
    admin_user_id = session.get('user_id')
    if new_status != 'Active' and user_id == admin_user_id:
        return jsonify({'status': 'error', 'message': 'You cannot suspend or deactivate your own account.'}), 400

    conn = get_db()
    try:
        with conn.cursor() as cur:
            released = None
            if new_status != 'Active':
                # Never leave the system without an active administrator.
                cur.execute("SELECT user_role, user_account_status FROM User WHERE user_id = %s", (user_id,))
                target = cur.fetchone()
                if target and target['user_role'] == 'Admin' and target['user_account_status'] == 'Active':
                    cur.execute("""
                        SELECT COUNT(*) AS n FROM User
                        WHERE user_role = 'Admin' AND user_account_status = 'Active' AND user_id <> %s
                    """, (user_id,))
                    if cur.fetchone()['n'] == 0:
                        return jsonify({'status': 'error', 'message': 'This is the last active administrator account and cannot be suspended or deactivated.'}), 400

            # Increment token_version if suspended/deactivated so any existing sessions are immediately revoked
            if new_status in ['Suspended', 'Deactivated']:
                cur.execute("""
                    UPDATE User 
                    SET user_account_status = %s, user_token_version = IFNULL(user_token_version, 1) + 1, user_updated_at = NOW() 
                    WHERE user_id = %s
                """, (new_status, user_id))
            else:
                cur.execute("UPDATE User SET user_account_status = %s, user_updated_at = NOW() WHERE user_id = %s", (new_status, user_id))
            if cur.rowcount == 0:
                return jsonify({'status': 'error', 'message': 'User account not found.'}), 404
                
            # A counselor who can no longer sign in leaves nobody waiting on them
            if new_status != 'Active':
                cur.execute("SELECT counselor_id FROM Counselor WHERE user_id = %s", (user_id,))
                couns = cur.fetchone()
                if couns:
                    released = release_counselor_clients(cur, couns['counselor_id'], admin_user_id)

            # Log admin action into incident/audit
            cur.execute("""
                INSERT INTO SystemIncident (incident_code, affected_service, error_title, error_details, severity, incident_status)
                VALUES (%s, 'User Management', 'Administrative User Status Change', %s, 'Medium', 'Resolved')
            """, (f"AUDIT-USER-{user_id}", f"Admin #{admin_user_id} updated User #{user_id} status to {new_status}."))
        conn.commit()
        return jsonify({'status': 'success', 'new_status': new_status, 'released': released})
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error changing status for user_id={user_id}: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to change user status.'}), 500
    finally:
        conn.close()


@auth_bp.route('/api/admin/users', methods=['GET'])
@roles_required('admin')
def admin_users_list():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT u.user_id, u.user_full_name as name, u.user_email as email, u.user_role as role,
                       u.user_account_status as status,
                       c.client_id, IFNULL(c.client_risk_level, 'Minimal') as risk_level,
                       couns.counselor_id, couns.counselor_specialization as specialization, 
                       couns.counselor_availability_status as availability
                FROM User u
                LEFT JOIN Client c ON u.user_id = c.user_id
                LEFT JOIN Counselor couns ON u.user_id = couns.user_id
                ORDER BY CASE u.user_role WHEN 'Admin' THEN 1 WHEN 'Counselor' THEN 2 WHEN 'Client' THEN 3 ELSE 4 END, u.user_id ASC
            """)
            users = [dict(row) for row in cur.fetchall()]
        return jsonify({'users': users})
    finally:
        conn.close()


@auth_bp.route('/api/admin/counselors', methods=['POST'])
@roles_required('admin')
def admin_create_counselor():
    """
    Admin creates a counselor account. Counselors cannot self-register, so this is how
    new clinicians join. The admin sets a starting password, which the counselor can
    change from their profile.
    """
    data = request.get_json(silent=True) or {}
    name = (data.get('name') or '').strip()
    email = (data.get('email') or '').strip().lower()
    password = data.get('password') or ''
    phone = (data.get('phone_number') or '').strip()
    specialization = (data.get('specialization') or '').strip()
    qualification = (data.get('qualification') or '').strip()
    license_number = (data.get('license_number') or '').strip()
    bio = (data.get('bio') or '').strip()

    if not name or not email or not password or not specialization:
        return jsonify({'status': 'error', 'message': 'Name, email, password and specialisation are required.'}), 400
    if not EMAIL_REGEX.match(email):
        return jsonify({'status': 'error', 'message': 'Invalid email address format.'}), 400
    if len(password) < 8:
        return jsonify({'status': 'error', 'message': 'Password must be at least 8 characters long.'}), 400
    limits = (('Name', name, 255), ('Email', email, 254), ('Phone number', phone, 50),
              ('Specialisation', specialization, 255), ('Qualification', qualification, 255),
              ('Licence number', license_number, 100), ('Bio', bio, 2000))
    for label, value, limit in limits:
        if len(value) > limit:
            return jsonify({'status': 'error', 'message': f'{label} cannot exceed {limit:,} characters.'}), 400

    # Years of experience is optional: a whole number from 0 to 60
    raw_years = data.get('years_experience')
    years = None
    if raw_years not in (None, ''):
        if isinstance(raw_years, bool):
            return jsonify({'status': 'error', 'message': 'Years of experience must be a whole number from 0 to 60.'}), 400
        try:
            years = int(str(raw_years).strip())
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'Years of experience must be a whole number from 0 to 60.'}), 400
        if not 0 <= years <= 60:
            return jsonify({'status': 'error', 'message': 'Years of experience must be a whole number from 0 to 60.'}), 400

    admin_user_id = session.get('user_id')
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM User WHERE user_email = %s", (email,))
            if cur.fetchone():
                return jsonify({'status': 'error', 'message': 'An account with this email address already exists.'}), 400

            cur.execute("""
                INSERT INTO User (user_full_name, user_email, user_password, user_phone_number, user_role, user_account_status)
                VALUES (%s, %s, %s, %s, 'Counselor', 'Active')
            """, (name, email, generate_password_hash(password, method='pbkdf2:sha256'), phone))
            user_id = cur.lastrowid
            cur.execute("""
                INSERT INTO Counselor (user_id, counselor_specialization, counselor_qualification,
                                       counselor_license_number, counselor_years_experience,
                                       counselor_availability_status, counselor_bio)
                VALUES (%s, %s, %s, %s, %s, 'Available', %s)
            """, (user_id, specialization, qualification or None, license_number or None, years, bio or None))
            counselor_id = cur.lastrowid

            cur.execute("""
                INSERT INTO Notification (user_id, notification_title, notification_message, notification_type)
                VALUES (%s, 'Welcome to MindVision',
                        'Your counselor account is ready. Please change the starting password from your profile.', 'System')
            """, (user_id,))
            # Audit trail, same as account-status changes (excluded from service incidents)
            cur.execute("""
                INSERT INTO SystemIncident (incident_code, affected_service, error_title, error_details, severity, incident_status)
                VALUES (%s, 'User Management', 'Counselor Account Created', %s, 'Low', 'Resolved')
            """, (f"AUDIT-USER-{user_id}", f"Admin #{admin_user_id} created counselor account User #{user_id}."))
        conn.commit()
        return jsonify({
            'status': 'success',
            'message': f'Counselor account created for {name}.',
            'user_id': user_id,
            'counselor_id': counselor_id
        }), 201
    except pymysql.err.IntegrityError:
        conn.rollback()
        return jsonify({'status': 'error', 'message': 'An account with this email address already exists.'}), 400
    except Exception as e:
        conn.rollback()
        logger.exception(f"Error creating counselor account for email={email}: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to create the counselor account.'}), 500
    finally:
        conn.close()


@auth_bp.route('/api/admin/migrate_encryption', methods=['POST'])
@roles_required('admin')
def admin_migrate_encryption():
    """
    Administrative endpoint to scan and encrypt any legacy plaintext clinical records.
    Idempotent and safe to run on existing deployments.
    """
    conn = get_db()
    try:
        stats = migrate_legacy_plaintext_records(conn)
        return jsonify({
            'status': 'success',
            'message': 'Legacy plaintext migration check completed.',
            'migration_summary': stats
        })
    except Exception as e:
        logger.exception(f"Error during legacy encryption migration: {e}")
        return jsonify({'status': 'error', 'message': 'Failed to complete plaintext migration.'}), 500
    finally:
        conn.close()
