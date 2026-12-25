"""
Brings an existing MindVision database up to the current schema WITHOUT touching its data
(unlike init_db.py, which empties every table). Safe to run more than once.

Run from webapp/:   venv/Scripts/python.exe migrate_db.py
"""
import os
import sys

import pymysql

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schema.sql')

# Columns added after the first release: (table, column, column definition)
NEW_COLUMNS = [
    ('User', 'user_email_verified', 'user_email_verified TINYINT(1) NOT NULL DEFAULT 1'),
    # Profiling model v2 (types, standards-based severity) and the DASS-21 questionnaire
    ('ClinicalAssessment', 'ca_subscale_scores', 'ca_subscale_scores VARCHAR(255)'),
    ('AIRiskProfile', 'risk_primary_condition', 'risk_primary_condition VARCHAR(40)'),
    ('AIRiskProfile', 'risk_profile_detail', 'risk_profile_detail MEDIUMTEXT'),
    ('AIRiskProfile', 'risk_model_version', 'risk_model_version VARCHAR(20)'),
    # Phase 2 validation confirms the type of issue (17 Dec 2026)
    ('TriageRecord', 'triage_confirmed_type', 'triage_confirmed_type TEXT'),
    ('TriageHistory', 'history_confirmed_type', 'history_confirmed_type TEXT'),
]


def schema_statements():
    """schema.sql split into single statements (PyMySQL runs one statement per call)."""
    with open(SCHEMA_PATH, 'r', encoding='utf-8') as f:
        schema = f.read()
    statements = []
    for chunk in schema.split(';'):
        # Drop full-line comments so each statement starts with its SQL keyword
        code_lines = [ln for ln in chunk.splitlines() if ln.strip() and not ln.strip().startswith('--')]
        if code_lines:
            statements.append('\n'.join(code_lines).strip())
    return statements


def _scalar(cur):
    row = cur.fetchone()
    if row is None:
        return None
    return list(row.values())[0] if isinstance(row, dict) else row[0]


def _table_exists(cur, table):
    cur.execute("SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s", (table,))
    return _scalar(cur) > 0


def ensure_schema(conn):
    """Creates missing tables and indexes and adds missing columns. Returns a list of changes made."""
    changes = []
    with conn.cursor() as cur:
        for statement in schema_statements():
            head = ' '.join(statement.split()[:6]).upper()
            if not (head.startswith('CREATE TABLE IF NOT EXISTS') or head.startswith('CREATE INDEX')):
                continue
            new_table = None
            if head.startswith('CREATE TABLE'):
                name = statement.split()[5].strip('`(')
                if not _table_exists(cur, name):
                    new_table = name
            try:
                cur.execute(statement)
            except pymysql.err.MySQLError as e:
                if e.args and e.args[0] == 1061:   # index already exists
                    continue
                if e.args and e.args[0] == 1071 and head.startswith('CREATE INDEX'):
                    # An older database whose column is wider than schema.sql: the index is only a
                    # speed-up, so report it and carry on rather than stop the migration.
                    changes.append(f'skipped index {statement.split()[2]} (column too wide on this database)')
                    continue
                raise
            if new_table:
                changes.append(f'created table {new_table}')
            elif head.startswith('CREATE INDEX'):
                changes.append(f'created index {statement.split()[2]}')
        for table, column, definition in NEW_COLUMNS:
            cur.execute("""
                SELECT COUNT(*) FROM information_schema.COLUMNS
                WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s
            """, (table, column))
            if _scalar(cur) == 0:
                cur.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")
                changes.append(f'added column {table}.{column}')
    conn.commit()
    return changes


def backfill_triage_history(conn):
    """
    Phase 2 validations made before the history log existed are recorded on the triage case
    (who, when, level, vital notes). Copy them into TriageHistory once, so the timeline is not empty.
    """
    from backend.crypto_service import encrypt_text
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM TriageHistory")
        if _scalar(cur):
            return 0
        cur.execute("""
            SELECT triage_id, client_id, triage_validated_by, triage_validated_at,
                   triage_pre_vital_priority, triage_post_vital_priority, triage_vital_notes
            FROM TriageRecord
            WHERE triage_validated_at IS NOT NULL
            ORDER BY triage_validated_at
        """)
        rows = cur.fetchall()
        note = encrypt_text('Recorded before the history log was added: this is the latest validation or '
                            're-classification on this case. Earlier notes are in the case notes.')
        for r in rows:
            r = r if isinstance(r, dict) else dict(zip(
                ('triage_id', 'client_id', 'triage_validated_by', 'triage_validated_at',
                 'triage_pre_vital_priority', 'triage_post_vital_priority', 'triage_vital_notes'), r))
            cur.execute("""
                INSERT INTO TriageHistory (client_id, triage_id, history_action, history_actor_id,
                                           history_from_level, history_to_level, history_notes,
                                           history_vital_notes, history_created_at)
                VALUES (%s, %s, 'Phase 2 validated', %s, %s, %s, %s, %s, %s)
            """, (r['client_id'], r['triage_id'], r['triage_validated_by'], r['triage_pre_vital_priority'],
                  r['triage_post_vital_priority'], note, r['triage_vital_notes'], r['triage_validated_at']))
    conn.commit()
    return len(rows)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    connection = pymysql.connect(
        host=os.environ.get('DB_HOST', 'localhost'),
        user=os.environ.get('DB_USER', 'root'),
        password=os.environ.get('DB_PASSWORD', ''),
        database=os.environ.get('DB_NAME', 'mindvision'),
        cursorclass=pymysql.cursors.DictCursor,
    )
    try:
        made = ensure_schema(connection)
        print('Schema:', ', '.join(made) if made else 'already up to date')
        print('Triage history entries backfilled:', backfill_triage_history(connection))
    finally:
        connection.close()
