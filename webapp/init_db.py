import os
import sys
import pymysql
from werkzeug.security import generate_password_hash

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backend.crypto_service import encrypt_text  # noqa: E402

_IMG = 'https://images.unsplash.com/{}?auto=format&fit=crop&q=80&w=600'

# Self-help library. Titles, years and descriptions were checked against each linked page (28 Oct 2026).
LIBRARY_RESOURCES = [
    {'title': '[Workbook] Back from the Bluez: Coping with Depression (CCI)', 'category': 'Depression', 'type': 'E-Book',
     'url': 'https://www.cci.health.wa.gov.au/Resources/Looking-After-Yourself/Depression',
     'description': 'Free 9-module self-help workbook from the Centre for Clinical Interventions (WA Department of Health), with information sheets and worksheets on depression.',
     'image': _IMG.format('photo-1544716278-ca5e3f4abd8c')},
    {'title': '[Workbook] What? Me Worry? Mastering Your Worries (CCI)', 'category': 'Anxiety', 'type': 'E-Book',
     'url': 'https://www.cci.health.wa.gov.au/Resources/Looking-After-Yourself/Worry-and-Rumination',
     'description': 'Free 10-module self-help workbook from the Centre for Clinical Interventions on worry and generalised anxiety, with information sheets and worksheets.',
     'image': _IMG.format('photo-1499209974431-9dddcece7f88')},
    {'title': '[Workbook] When Panic Attacks (CCI)', 'category': 'Anxiety', 'type': 'E-Book',
     'url': 'https://www.cci.health.wa.gov.au/Resources/Looking-After-Yourself/Panic',
     'description': 'Free 7-module self-help workbook from the Centre for Clinical Interventions on panic, with information sheets and worksheets.',
     'image': _IMG.format('photo-1506126613408-eca07ce68773')},
    {'title': '[Guide] Doing What Matters in Times of Stress: An Illustrated Guide (WHO, 2020)', 'category': 'Therapy', 'type': 'E-Book',
     'url': 'https://www.who.int/publications/i/item/9789240003927',
     'description': 'World Health Organization stress-management guide teaching practical self-help skills that take a few minutes a day, usable alone or with the accompanying audio exercises.',
     'image': _IMG.format('photo-1508873696983-2df5293cb325')},
    {'title': '[Workbook] Stepping Out of Social Anxiety (CCI)', 'category': 'Anxiety', 'type': 'E-Book',
     'url': 'https://www.cci.health.wa.gov.au/Resources/Looking-After-Yourself/Social-Anxiety',
     'description': 'Free 10-module self-help workbook from the Centre for Clinical Interventions on social anxiety, with information sheets and worksheets.',
     'image': _IMG.format('photo-1517486808906-6ca8b3f04846')},
    {'title': '[Article] What causes depression? (Harvard Health Publishing, 2022)', 'category': 'Depression', 'type': 'Article',
     'url': 'https://www.health.harvard.edu/mind-and-mood/what-causes-depression',
     'description': 'Explains that depression is not simply a "chemical imbalance" and is linked to several factors, including faulty mood regulation, genetic vulnerability and stressful life events, and the brain areas involved.',
     'image': _IMG.format('photo-1507679799987-c73779587ccf')},
    {'title': '[Guide] Anxiety Disorders (National Institute of Mental Health)', 'category': 'Anxiety', 'type': 'Article',
     'url': 'https://www.nimh.nih.gov/health/topics/anxiety-disorders',
     'description': 'NIMH overview of generalised anxiety, panic, social anxiety and phobia-related disorders, with research information and links to help and support.',
     'image': _IMG.format('photo-1518495973542-4542c06a5843')},
    {'title': '[Guide] Depression (American Psychological Association)', 'category': 'Depression', 'type': 'Article',
     'url': 'https://www.apa.org/topics/depression',
     'description': "The American Psychological Association's topic page on depression.",
     'image': _IMG.format('photo-1499750310107-5fef28a66643')},
    {'title': '[Guide] Depression: Diagnosis and Treatment (Mayo Clinic)', 'category': 'Depression', 'type': 'Article',
     'url': 'https://www.mayoclinic.org/diseases-conditions/depression/diagnosis-treatment/drc-20356013',
     'description': "Mayo Clinic's page on how depression is diagnosed and treated.",
     'image': _IMG.format('photo-1519834785169-98be25ec3f84')},
    {'title': '[Journal] Cognitive behavior therapy vs. control conditions, other psychotherapies, pharmacotherapies and combined treatment for depression (Cuijpers et al., 2023)', 'category': 'Depression', 'type': 'Journal',
     'url': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC9840507/',
     'description': 'World Psychiatry 22(1):105-115. Meta-analysis of 409 trials (52,702 patients) comparing CBT for depression with control conditions, other psychotherapies, medication and combined treatment.',
     'image': _IMG.format('photo-1456513080510-7bf3a84b82f8')},
    {'title': '[Journal] The Efficacy of Cognitive Behavioral Therapy: A Review of Meta-analyses (Hofmann et al., 2012)', 'category': 'Anxiety', 'type': 'Journal',
     'url': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC3584580/',
     'description': 'Cognitive Therapy and Research 36(5):427-440. Reviews a representative sample of 106 out of 269 identified meta-analyses of CBT across a wide range of problems, including anxiety disorders and depression.',
     'image': _IMG.format('photo-1532094349884-543bc11b234d')},
    {'title': '[Journal] How effective are cognitive behavior therapies for major depression and anxiety disorders? A meta-analytic update (Cuijpers et al., 2016)', 'category': 'Therapy', 'type': 'Journal',
     'url': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5032489/',
     'description': 'World Psychiatry 15(3):245-258. Meta-analysis of 144 trials (11,030 patients) of CBT for major depression, generalised anxiety disorder, panic disorder and social anxiety disorder.',
     'image': _IMG.format('photo-1506126613408-eca07ce68773')},
]

# Old (wrong or outdated) links mapped to the corrected link, used when updating an existing database
LIBRARY_URL_FIXES = {
    'https://www.who.int/publications/i/item/9789240003910': 'https://www.who.int/publications/i/item/9789240003927',
    'https://www.ncbi.nlm.nih.gov/pmc/articles/PMC9840567/': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC9840507/',
    'https://www.ncbi.nlm.nih.gov/pmc/articles/PMC3584580/': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC3584580/',
    'https://www.ncbi.nlm.nih.gov/pmc/articles/PMC5032489/': 'https://pmc.ncbi.nlm.nih.gov/articles/PMC5032489/',
}

def init_db():
    conn = pymysql.connect(
        host=os.environ.get('DB_HOST', 'localhost'),
        user=os.environ.get('DB_USER', 'root'),
        password=os.environ.get('DB_PASSWORD', ''),
        database=os.environ.get('DB_NAME', 'mindvision'),
        cursorclass=pymysql.cursors.DictCursor
    )
    
    cur = conn.cursor()
    
    schema_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schema.sql')
    with open(schema_path, 'r', encoding='utf-8') as f:
        schema = f.read()

    # pymysql doesn't have executescript, so we split by ';'
    # (comment-only fragments are skipped)
    statements = []
    for chunk in schema.split(';'):
        code_lines = [ln for ln in chunk.splitlines() if ln.strip() and not ln.strip().startswith('--')]
        if code_lines:
            statements.append(chunk.strip())
    for statement in statements:
        try:
            cur.execute(statement)
        except pymysql.err.MySQLError as e:
            # 1061 = duplicate key name: the index already exists from a previous run
            if e.args and e.args[0] == 1061:
                continue
            raise
        
    # Older databases: add columns that CREATE TABLE IF NOT EXISTS cannot add to existing tables
    from migrate_db import ensure_schema
    ensure_schema(conn)

    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    cur.execute("TRUNCATE TABLE EmailOutbox")
    cur.execute("TRUNCATE TABLE RecordAccessLog")
    cur.execute("TRUNCATE TABLE SafetyPlan")
    cur.execute("TRUNCATE TABLE CounselorLeave")
    cur.execute("TRUNCATE TABLE CounselorHours")
    cur.execute("TRUNCATE TABLE TriageHistory")
    cur.execute("TRUNCATE TABLE AuthCode")
    cur.execute("TRUNCATE TABLE SystemIncident")
    cur.execute("TRUNCATE TABLE SystemHealthLog")
    cur.execute("TRUNCATE TABLE Notification")
    cur.execute("TRUNCATE TABLE TriageRecord")
    cur.execute("TRUNCATE TABLE AIRiskProfile")
    cur.execute("TRUNCATE TABLE ClinicalAssessment")
    cur.execute("TRUNCATE TABLE Feedback")
    cur.execute("TRUNCATE TABLE ResourceLibrary")
    cur.execute("TRUNCATE TABLE Chat")
    cur.execute("TRUNCATE TABLE ClinicalProgress")
    cur.execute("TRUNCATE TABLE Appointment")
    cur.execute("TRUNCATE TABLE Counselor")
    cur.execute("TRUNCATE TABLE Client")
    cur.execute("TRUNCATE TABLE User")
    cur.execute("SET FOREIGN_KEY_CHECKS = 1")

    # 1. Users
    admin_hash = generate_password_hash('admin123', method='pbkdf2:sha256')
    counselor_hash = generate_password_hash('counselor123', method='pbkdf2:sha256')
    client_hash = generate_password_hash('client123', method='pbkdf2:sha256')

    cur.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role) VALUES (%s, %s, %s, 'Admin')", ('Admin User', 'admin@mindvision.com', admin_hash))
    cur.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role) VALUES (%s, %s, %s, 'Counselor')", ('Dr. Smith', 'counselor@mindvision.com', counselor_hash))
    cur.execute("INSERT INTO User (user_full_name, user_email, user_password, user_role) VALUES (%s, %s, %s, 'Client')", ('John Doe', 'client@mindvision.com', client_hash))
    
    # 2. Client & Counselor details (demo accounts; risk stays at the default until the client is assessed)
    cur.execute("INSERT INTO Counselor (user_id, counselor_specialization, counselor_bio) VALUES (2, 'CBT', 'Expert in CBT.')")
    cur.execute("INSERT INTO Client (user_id) VALUES (3)")

    # 3. Demo appointment linking the demo client and counselor
    cur.execute("INSERT INTO Appointment (client_id, counselor_id, appoint_date, appoint_status) VALUES (1, 1, '2026-06-25', 'Scheduled')")

    # 4. Demo progress note (stored encrypted, like all clinical text)
    cur.execute(
        "INSERT INTO ClinicalProgress (client_id, counselor_id, cp_goal_parameter, cp_milestone, cp_activity_notes) VALUES (1, 1, %s, %s, %s)",
        ('Reduce anxiety', 'Week 1', encrypt_text('Demo note: client practised breathing exercises.'))
    )

    # 5. Demo chat (stored encrypted)
    cur.execute("INSERT INTO Chat (user_id, counselor_id, chat_status, chat_content, chat_role) VALUES (3, 1, 'Delivered', %s, 'Counselor')",
                (encrypt_text('Hello John, how are you feeling today?'),))
    cur.execute("INSERT INTO Chat (user_id, counselor_id, chat_status, chat_content, chat_role) VALUES (3, 1, 'Delivered', %s, 'Client')",
                (encrypt_text('I am feeling a bit anxious but managing.'),))

    # 6. Library Resources (titles and descriptions checked against the linked pages)
    for m in LIBRARY_RESOURCES:
        cur.execute(
            "INSERT INTO ResourceLibrary (user_id, lib_title, lib_category, lib_type, lib_file_path, lib_description, lib_image_url) VALUES (1, %s, %s, %s, %s, %s, %s)",
            (m['title'], m['category'], m['type'], m['url'], m['description'], m['image'])
        )

    # 7. Demo caseload link: the demo counselor accepted the demo client an hour ago, so the demo chat above
    # (both have written) is a consultation held after acceptance and Phase 2 validation is open.
    # No assessment, AI risk profile, feedback, incidents or health logs are seeded:
    # those must come from real use of the system.
    cur.execute(
        "INSERT INTO TriageRecord (client_id, counselor_id, triage_notes, triage_status, triage_reviewed_at) "
        "VALUES (1, 1, %s, 'Accepted', NOW() - INTERVAL 1 HOUR)",
        (encrypt_text('Demo seed: case accepted by the demo counselor.'),)
    )
    cur.execute(
        "INSERT INTO TriageHistory (client_id, triage_id, history_action, history_actor_id, history_notes, history_created_at) "
        "VALUES (1, %s, 'Accepted', 2, %s, NOW() - INTERVAL 1 HOUR)",
        (cur.lastrowid, encrypt_text('Demo seed: case accepted by the demo counselor.'))
    )

    conn.commit()
    conn.close()
    print("MySQL database initialized with demo accounts and library resources (no telemetry or assessment data seeded).")

if __name__ == '__main__':
    init_db()
