"""
Outgoing email: verification and password-reset codes, and the alerts and reminders of alert_service.py.

Configure SMTP with environment variables, or put the same KEY=VALUE lines in webapp/.mail.env
(environment variables win):
  MAIL_SERVER    e.g. smtp.gmail.com
  MAIL_PORT      587 for STARTTLS (default) or 465 for SSL
  MAIL_USERNAME  the account that sends the mail
  MAIL_PASSWORD  its password (for Gmail, an app password)
  MAIL_FROM      optional From address, defaults to MAIL_USERNAME
  MAIL_USE_SSL   1 to use SSL (port 465) instead of STARTTLS
  MAIL_APP_URL   optional address of the web app, given in alerts and reminders (e.g. https://mindvision.example)

Without a mail account in development (no MAIL_SERVER, or MAIL_PASSWORD left empty), each message is appended to
webapp/dev_mail_outbox.log and written to the server log instead of being sent. Messages to the demo and test
addresses (FILE_ONLY_DOMAINS) always go there in development: nobody here owns those mailboxes. In production a mail
account is required.
"""
import logging
import os
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage

logger = logging.getLogger('MindVision.Mail')

_WEBAPP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIL_ENV_FILE = os.path.join(_WEBAPP_DIR, '.mail.env')
DEV_OUTBOX = os.path.join(_WEBAPP_DIR, 'dev_mail_outbox.log')
_IS_PRODUCTION = os.environ.get('FLASK_ENV') == 'production' or os.environ.get('ENVIRONMENT') == 'production'


# The seeded demo accounts, the addresses used by webapp/tests, and domains reserved for examples: never mailed for
# real in development
FILE_ONLY_DOMAINS = ('mindvision.com', 'test.com', 't.com', 'example.com', 'example.org', 'example.net',
                     '.example', '.test', '.invalid')


class MailError(Exception):
    """The message could not be delivered to the mail server."""


def _settings():
    values = {}
    if os.path.exists(MAIL_ENV_FILE):
        with open(MAIL_ENV_FILE, encoding='utf-8-sig') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    if key.strip().startswith('MAIL_'):
                        values[key.strip()] = value.strip().strip('"').strip("'")
    for key in ('MAIL_SERVER', 'MAIL_PORT', 'MAIL_USERNAME', 'MAIL_PASSWORD', 'MAIL_FROM', 'MAIL_USE_SSL', 'MAIL_APP_URL'):
        if os.environ.get(key):
            values[key] = os.environ[key]
    if 'gmail' in values.get('MAIL_SERVER', ''):      # Google shows an app password in groups of four
        values['MAIL_PASSWORD'] = ''.join(values.get('MAIL_PASSWORD', '').split())
    return values


def is_configured(cfg=None):
    """A mail server is named, and its account has a password (a server without an account needs none)."""
    cfg = _settings() if cfg is None else cfg
    return bool(cfg.get('MAIL_SERVER') and (cfg.get('MAIL_PASSWORD') or not cfg.get('MAIL_USERNAME')))


def kept_in_file(to_address, cfg=None):
    """True when an email to this address is written to the development outbox file instead of being sent."""
    if _IS_PRODUCTION:
        return False
    domain = to_address.rsplit('@', 1)[-1].strip().lower()
    return (not is_configured(cfg)
            or any(domain == d or domain.endswith(d if d.startswith('.') else '.' + d) for d in FILE_ONLY_DOMAINS))


def app_url():
    """Address of the web app for emails that ask someone to sign in, or '' when it is not set."""
    return (_settings().get('MAIL_APP_URL') or '').strip().rstrip('/')


def send_email(to_address, subject, body):
    """Sends a plain-text email. Raises MailError if it cannot be delivered."""
    cfg = _settings()
    if _IS_PRODUCTION and not is_configured(cfg):
        raise MailError('No mail account is configured.')
    if kept_in_file(to_address, cfg):
        # Development: keep the message locally so codes can still be used for testing
        stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        with open(DEV_OUTBOX, 'a', encoding='utf-8') as f:
            f.write(f"=== {stamp}\nTo: {to_address}\nSubject: {subject}\n\n{body}\n\n")
        logger.warning(f"No mail account, or a demo address: email to {to_address} written to {DEV_OUTBOX} instead of being sent.")
        print(f"[dev mail] To: {to_address} | {subject}\n{body}")
        return

    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = cfg.get('MAIL_FROM') or cfg.get('MAIL_USERNAME')
    msg['To'] = to_address
    msg.set_content(body)
    try:
        port = int(cfg.get('MAIL_PORT') or (465 if cfg.get('MAIL_USE_SSL') == '1' else 587))
        if cfg.get('MAIL_USE_SSL') == '1' or port == 465:
            with smtplib.SMTP_SSL(cfg['MAIL_SERVER'], port, context=ssl.create_default_context(), timeout=15) as smtp:
                if cfg.get('MAIL_USERNAME'):
                    smtp.login(cfg['MAIL_USERNAME'], cfg.get('MAIL_PASSWORD', ''))
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(cfg['MAIL_SERVER'], port, timeout=15) as smtp:
                smtp.starttls(context=ssl.create_default_context())
                if cfg.get('MAIL_USERNAME'):
                    smtp.login(cfg['MAIL_USERNAME'], cfg.get('MAIL_PASSWORD', ''))
                smtp.send_message(msg)
    except (smtplib.SMTPException, OSError, ValueError) as e:   # ValueError: a port or password that cannot be used
        logger.exception(f"Sending email to {to_address} failed: {e}")
        raise MailError(str(e)) from e
