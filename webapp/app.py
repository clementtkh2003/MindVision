import os
import sys
import time
from datetime import date, datetime, timedelta
from flask import Flask, request, jsonify, render_template, redirect, url_for, session
from flask.json.provider import DefaultJSONProvider
from flask_cors import CORS
from flask_socketio import SocketIO

# Ensure webapp directory is on python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from modules.common import get_db, record_api_latency, first_non_text_field, CRISIS_SUPPORT
from modules.auth_module import auth_bp
from modules.assessment_module import assessment_bp
from modules.ai_profiling_module import ai_profiling_bp
from modules.triage_module import triage_bp
from modules.progress_module import progress_bp, has_safety_plan
from modules.appointment_module import appointment_bp
from modules.chat_module import chat_bp, register_socketio_events
from modules.library_module import library_bp
from modules.feedback_module import feedback_bp
from modules.notification_module import notification_bp
from modules.system_incident_module import system_incident_bp
from backend import alert_service

app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'templates'),
    static_folder=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')
)


class LocalTimeJSONProvider(DefaultJSONProvider):
    """Dates in JSON as 'YYYY-MM-DD HH:MM:SS' / 'YYYY-MM-DD'.

    The database stores local (Malaysia) time without a zone. Flask's default writes datetimes as
    'Wed, 02 Dec 2026 17:01:09 GMT', which browsers then shift by 8 hours.
    """
    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return o.strftime('%Y-%m-%d %H:%M:%S')
        if isinstance(o, date):
            return o.isoformat()
        return DefaultJSONProvider.default(o)


app.json = LocalTimeJSONProvider(app)

# Security & Environment Configuration
is_production = os.environ.get('FLASK_ENV') == 'production' or os.environ.get('ENVIRONMENT') == 'production'
secret_key = os.environ.get('SECRET_KEY')
if not secret_key:
    if is_production:
        raise RuntimeError("FATAL: SECRET_KEY environment variable is required in production mode.")
    secret_key = 'mindvision_secure_development_key_change_in_production'

app.secret_key = secret_key

# Hardened Session Cookie Settings
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=is_production,
    PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    TEMPLATES_AUTO_RELOAD=not is_production
)
app.jinja_env.auto_reload = not is_production

# CORS configuration: Restrict to explicit origins (Reject wildcard in production)
cors_origin_env = os.environ.get('CORS_ORIGIN')
if is_production:
    if cors_origin_env and cors_origin_env.strip() != '*':
        cors_origins = [o.strip() for o in cors_origin_env.split(',') if o.strip()]
    else:
        # Strictly explicit trusted production domains
        cors_origins = ["https://mindvision.health", "https://app.mindvision.health"]
else:
    # Development explicit origins (the web portal on this machine)
    if cors_origin_env and cors_origin_env.strip() != '*':
        cors_origins = [o.strip() for o in cors_origin_env.split(',') if o.strip()]
    else:
        cors_origins = [
            "http://localhost:3000", "http://localhost:5000", "http://127.0.0.1:5000"
        ]
        # Also accept the port this server runs on, so chat and video work when PORT is not 5000
        dev_port = os.environ.get('PORT', '5000')
        for origin in (f"http://localhost:{dev_port}", f"http://127.0.0.1:{dev_port}"):
            if origin not in cors_origins:
                cors_origins.append(origin)

CORS(app, origins=cors_origins, supports_credentials=True)
socketio = SocketIO(app, cors_allowed_origins=cors_origins)

# =========================================================================
# REAL API LATENCY TELEMETRY HOOKS
# =========================================================================
@app.before_request
def start_request_timer():
    request._start_time = time.perf_counter()

@app.before_request
def reject_non_text_fields():
    """A number or list sent where text is expected gets a clear 400 instead of a server error."""
    if request.method in ('POST', 'PUT', 'PATCH') and request.is_json:
        data = request.get_json(silent=True)
        # Routes read fields with data.get(...), so a JSON string or list would crash them
        if data is not None and not isinstance(data, dict):
            msg = 'The request body must be a JSON object.'
            return jsonify({'status': 'error', 'error': msg, 'message': msg}), 400
        bad_field = first_non_text_field(data)
        if bad_field:
            msg = f"The field '{bad_field}' must be text."
            return jsonify({'status': 'error', 'error': msg, 'message': msg}), 400
    return None

@app.after_request
def record_request_metrics(response):
    if hasattr(request, '_start_time'):
        duration_ms = (time.perf_counter() - request._start_time) * 1000.0
        record_api_latency(duration_ms)
    return response

# =========================================================================
# MODULAR BLUEPRINT REGISTRATION (11 Functional Modules from FYP)
# =========================================================================
# 1. User Authentication Module
app.register_blueprint(auth_bp)

# 2. Clinical Assessment Module
app.register_blueprint(assessment_bp)

# 3. AI Profiling Engine Module
app.register_blueprint(ai_profiling_bp)

# 4. Counselor Triage Module
app.register_blueprint(triage_bp)

# 5. Client Progress Module
app.register_blueprint(progress_bp)

# 6. AI Appointment Matching Module
app.register_blueprint(appointment_bp)

# 7. Secure Consultation Chat & WebRTC Module
app.register_blueprint(chat_bp)

# 8. Automated Resource Library Module
app.register_blueprint(library_bp)

# 9. Therapy Feedback & Quality Report Module
app.register_blueprint(feedback_bp)

# 10. Notification & Alert Module
app.register_blueprint(notification_bp)

# 11. System Incident & Infrastructure Telemetry Module
app.register_blueprint(system_incident_bp)

# Register real-time SocketIO consultation events
register_socketio_events(socketio)

@app.context_processor
def client_support_for_every_page():
    """
    The Malaysian crisis contacts, so a page can show them at any time and not only after a flagged result, and
    has_safety_plan, which the client's menu calls.
    """
    return {'helplines': CRISIS_SUPPORT, 'has_safety_plan': has_safety_plan}


# Universal url_for resolver fallback across modular blueprints
@app.url_build_error_handlers.append
def handle_build_error(error, endpoint, values):
    for bp in app.blueprints:
        candidate = f"{bp}.{endpoint}"
        if candidate in app.view_functions:
            return url_for(candidate, **values)
    return None

# Generic Production Error Handlers
@app.errorhandler(500)
def handle_server_error(e):
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error', 'message': 'An internal server error occurred.'}), 500
    return render_template('error.html', error_message="An unexpected server error occurred."), 500

@app.errorhandler(404)
def handle_not_found(e):
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error', 'message': 'Endpoint not found.'}), 404
    return render_template('error.html', error_message="Page not found."), 404

if __name__ == '__main__':
    # Alert emails, session reminders and repeated alerts for waiting cases (backend/alert_service.py). A production
    # server that imports this file instead of running it has to start this task itself.
    socketio.start_background_task(alert_service.run_forever)
    # For local development with Flask-SocketIO. For production, deploy with Gunicorn/Eventlet.
    port = int(os.environ.get('PORT', '5000'))
    socketio.run(app, debug=False, port=port, host='0.0.0.0', allow_unsafe_werkzeug=True)
