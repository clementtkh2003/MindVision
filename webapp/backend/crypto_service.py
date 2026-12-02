import os
import base64
import hashlib
import logging
import secrets
from typing import Optional
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger('MindVision.CryptoService')

# Determine deployment environment
_IS_PRODUCTION = (
    os.environ.get('FLASK_ENV') == 'production' or 
    os.environ.get('ENVIRONMENT') == 'production'
)

def _resolve_master_key() -> str:
    """
    Resolves the 256-bit AES master key securely.
    - In production: strictly requires the MINDVISION_AES_KEY environment variable.
    - In development: if MINDVISION_AES_KEY is unset, persists a local randomly generated key file
      so that development data remains readable across restarts without hardcoding keys in source code.
    """
    env_key = os.environ.get('MINDVISION_AES_KEY')
    if env_key and env_key.strip():
        return env_key.strip()

    if _IS_PRODUCTION:
        raise RuntimeError(
            "FATAL SECURITY CONFIGURATION: MINDVISION_AES_KEY environment variable is strictly "
            "required in production mode. Refusing to start."
        )

    # Development-only local key file resolution
    dev_key_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    dev_key_file = os.path.join(dev_key_dir, '.dev_aes_master.key')

    if os.path.exists(dev_key_file):
        try:
            with open(dev_key_file, 'r', encoding='utf-8') as f:
                saved_key = f.read().strip()
                if saved_key:
                    return saved_key
        except Exception as e:
            logger.warning(f"Could not read local dev key file: {e}")

    # Generate a fresh 256-bit development key and save locally
    generated_key = secrets.token_hex(32)
    try:
        with open(dev_key_file, 'w', encoding='utf-8') as f:
            f.write(generated_key)
        # A new key cannot read anything encrypted with the old one, so make this impossible to miss.
        logger.warning(
            f"Generated a NEW development AES key in {dev_key_file}. Records encrypted with any "
            "previous key will no longer decrypt. Restore the old key file if this was not intended."
        )
    except Exception as e:
        logger.warning(f"Could not persist dev key to disk: {e}")

    return generated_key

_RAW_KEY = _resolve_master_key()
# 256-bit (32 bytes) key derivation via SHA-256
_KEY: bytes = hashlib.sha256(_RAW_KEY.encode('utf-8')).digest()
_CIPHER = AESGCM(_KEY)
_PREFIX = 'ENC::GCM::v1::'


def encrypt_text(plaintext: Optional[str]) -> Optional[str]:
    """
    Encrypts sensitive clinical text using AES-256-GCM with a cryptographically random 96-bit nonce.
    Returns string in format: ENC::GCM::v1::<base64(nonce + ciphertext + 128-bit tag)>
    Fail-closed: Never returns unencrypted plaintext upon an encryption exception.
    """
    if plaintext is None:
        return None
    if not isinstance(plaintext, str):
        raise TypeError("Plaintext to encrypt must be a text string.")
    if not plaintext.strip():
        return plaintext
    if plaintext.startswith(_PREFIX):
        # Already encrypted
        return plaintext

    try:
        nonce = os.urandom(12)  # 96-bit recommended nonce for AES-GCM
        raw_bytes = plaintext.encode('utf-8')
        # aesgcm.encrypt appends the 16-byte authentication tag directly to ciphertext
        ciphertext = _CIPHER.encrypt(nonce, raw_bytes, None)
        encoded = base64.b64encode(nonce + ciphertext).decode('utf-8')
        return f"{_PREFIX}{encoded}"
    except Exception as e:
        logger.exception("Clinical data encryption failed.")
        raise RuntimeError("Clinical data encryption failed. Operation aborted to prevent plaintext leakage.") from e


def decrypt_text(ciphertext: Optional[str]) -> Optional[str]:
    """
    Decrypts AES-256-GCM encrypted text.
    If the text is unencrypted/legacy plain text, returns it unchanged for backwards compatibility.
    """
    if ciphertext is None:
        return None
    if not isinstance(ciphertext, str):
        return str(ciphertext)
    if not ciphertext.startswith(_PREFIX):
        # Legacy unencrypted record
        return ciphertext

    try:
        raw_payload = base64.b64decode(ciphertext[len(_PREFIX):])
        if len(raw_payload) < 28:  # 12 nonce + 16 tag minimum
            logger.warning("Encrypted payload too short to contain valid nonce and authentication tag.")
            return "[Confidential Encrypted Content - Decryption Failed]"
        nonce = raw_payload[:12]
        cipher_with_tag = raw_payload[12:]
        decrypted_bytes = _CIPHER.decrypt(nonce, cipher_with_tag, None)
        return decrypted_bytes.decode('utf-8')
    except Exception as e:
        logger.exception("Clinical data decryption failed.")
        return "[Confidential Encrypted Content - Decryption Failed]"


def is_encrypted(text: Optional[str]) -> bool:
    """Checks if a string is encrypted under AES-256-GCM."""
    return bool(text and isinstance(text, str) and text.startswith(_PREFIX))


def migrate_legacy_plaintext_records(conn) -> dict:
    """
    Audits and securely encrypts legacy plaintext clinical records in place:
      - ClinicalAssessment (ca_journal)
      - TriageRecord (triage_notes, triage_vital_notes)
      - Chat (chat_content)
      - ClinicalProgress (cp_activity_notes)
      - Client (client_triage_notes)
    Guarantees idempotence: skips already encrypted records.
    """
    stats = {
        'assessments_migrated': 0,
        'triage_notes_migrated': 0,
        'chat_messages_migrated': 0,
        'progress_notes_migrated': 0,
        'client_triage_notes_migrated': 0
    }
    
    with conn.cursor() as cur:
        # 1. ClinicalAssessment
        cur.execute("SELECT ca_id, ca_journal FROM ClinicalAssessment WHERE ca_journal IS NOT NULL AND ca_journal != ''")
        for row in cur.fetchall():
            journal = row['ca_journal']
            if journal and not is_encrypted(journal):
                enc = encrypt_text(journal)
                cur.execute("UPDATE ClinicalAssessment SET ca_journal = %s WHERE ca_id = %s", (enc, row['ca_id']))
                stats['assessments_migrated'] += 1

        # 2. TriageRecord
        cur.execute("SELECT triage_id, triage_notes, triage_vital_notes FROM TriageRecord WHERE (triage_notes IS NOT NULL AND triage_notes != '') OR (triage_vital_notes IS NOT NULL AND triage_vital_notes != '')")
        for row in cur.fetchall():
            notes = row.get('triage_notes')
            vital_notes = row.get('triage_vital_notes')
            updated = False
            enc_notes = notes
            enc_vital = vital_notes

            if notes and not is_encrypted(notes):
                enc_notes = encrypt_text(notes)
                updated = True
            if vital_notes and not is_encrypted(vital_notes):
                enc_vital = encrypt_text(vital_notes)
                updated = True

            if updated:
                cur.execute("UPDATE TriageRecord SET triage_notes = %s, triage_vital_notes = %s WHERE triage_id = %s", (enc_notes, enc_vital, row['triage_id']))
                stats['triage_notes_migrated'] += 1

        # 3. Chat
        cur.execute("SELECT chat_id, chat_content FROM Chat WHERE chat_content IS NOT NULL AND chat_content != ''")
        for row in cur.fetchall():
            content = row['chat_content']
            if content and not is_encrypted(content):
                enc = encrypt_text(content)
                cur.execute("UPDATE Chat SET chat_content = %s WHERE chat_id = %s", (enc, row['chat_id']))
                stats['chat_messages_migrated'] += 1

        # 4. ClinicalProgress
        cur.execute("SELECT cp_id, cp_activity_notes FROM ClinicalProgress WHERE cp_activity_notes IS NOT NULL AND cp_activity_notes != ''")
        for row in cur.fetchall():
            notes = row['cp_activity_notes']
            if notes and not is_encrypted(notes):
                enc = encrypt_text(notes)
                cur.execute("UPDATE ClinicalProgress SET cp_activity_notes = %s WHERE cp_id = %s", (enc, row['cp_id']))
                stats['progress_notes_migrated'] += 1

        # 5. Client (copy of the latest validated triage notes)
        cur.execute("SELECT client_id, client_triage_notes FROM Client WHERE client_triage_notes IS NOT NULL AND client_triage_notes != ''")
        for row in cur.fetchall():
            notes = row['client_triage_notes']
            if notes and not is_encrypted(notes):
                enc = encrypt_text(notes)
                cur.execute("UPDATE Client SET client_triage_notes = %s WHERE client_id = %s", (enc, row['client_id']))
                stats['client_triage_notes_migrated'] += 1

    conn.commit()
    return stats


if __name__ == "__main__":
    test_msg = "Patient discloses recurrent panic attacks during stressful academic deadlines."
    enc = encrypt_text(test_msg)
    print("Plaintext:", test_msg)
    print("Ciphertext:", enc)
    dec = decrypt_text(enc)
    print("Decrypted:", dec)
    assert dec == test_msg, "Encryption/Decryption mismatch!"
    
    # Test unencrypted legacy fallback
    legacy = "This is a plain unencrypted note from legacy version."
    assert decrypt_text(legacy) == legacy, "Legacy fallback failed!"
    print("All CryptoService verification tests passed successfully!")
