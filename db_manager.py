"""
=============================================================================
GESTOR DE BASE DE DATOS POSTGRESQL - SISTEMA VIGÍA / ALERTA IA
=============================================================================
Trabaja estrictamente con las 12 tablas originales sin modificar su estructura:
  cameras, emergency_contacts, evidence, incident_categories, incidents,
  notifications, protocols, sirens, terms_acceptances, terms_and_conditions,
  users, zones.

La configuración se lee desde .env (ver .env.example).
"""

import hashlib
import os
import traceback
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

BASE_DIR = Path(__file__).resolve().parent
if load_dotenv is not None:
    load_dotenv(BASE_DIR / ".env")
    load_dotenv(BASE_DIR.parent / ".env")

DB_CONFIG = {
    "dbname": os.getenv("DB_NAME", "vigia_sos"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
    "host": os.getenv("DB_HOST", "localhost"),
    "port": int(os.getenv("DB_PORT", "5432")),
    "sslmode": os.getenv("DB_SSLMODE", "prefer"),
}

# Mapeo entre detecciones IA / SOS y la tabla original incident_categories
AI_CATEGORY_SPECS = {
    "persona_y_mano": ("AI_PERSON_HAND", "Persona y mano detectadas (IA)", "high", 0.70, 0),
    "persona": ("AI_PERSON", "Persona detectada (IA)", "high", 0.70, 0),
    "mano": ("AI_HAND", "Mano detectada (IA)", "medium", 0.65, 0),
    "movimiento": ("AI_MOTION", "Movimiento en escena (IA)", "low", 0.60, 0),
    "alerta_sos": ("SOS_PANIC", "Alerta Botón SOS", "critical", 0.99, 0),
}

CATEGORY_CODE_TO_TYPE = {
    "AI_PERSON_HAND": "persona_y_mano",
    "AI_PERSON": "persona",
    "AI_HAND": "mano",
    "AI_MOTION": "movimiento",
    "SOS_PANIC": "alerta_sos",
    "INTRUSION": "persona",
    "MOTION_NIGHT": "movimiento",
    "LOITERING": "persona",
}


def get_connection():
    """Obtiene una conexión activa a la base de datos PostgreSQL."""
    return psycopg2.connect(**DB_CONFIG)


def get_schema_path() -> Path:
    """Devuelve la ruta al DDL, tanto desde la raíz como desde mobile/."""
    candidates = (
        BASE_DIR / "database" / "vigia_schema.sql",
        BASE_DIR.parent / "database" / "vigia_schema.sql",
    )
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError("No se encontró database/vigia_schema.sql")


def ensure_schema():
    """Verifica conexión y crea las 12 tablas originales solo si aún no existen."""
    schema_sql = get_schema_path().read_text(encoding="utf-8")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(schema_sql)
        conn.commit()
    return True


def hash_pin(pin: str) -> str:
    """Genera hash SHA-256 para la contraseña o PIN numérico."""
    return hashlib.sha256(pin.strip().encode("utf-8")).hexdigest()


def test_db_connection():
    """Verifica si la base de datos está accesible."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                return True, f"Conexion a PostgreSQL '{DB_CONFIG['dbname']}' exitosa."
    except Exception as e:
        return False, f"Error al conectar a PostgreSQL: {e}"


# =============================================================================
# USUARIOS Y AUTENTICACIÓN (tabla: users)
# =============================================================================

def register_user(name: str, email: str = "", phone: str = None, password: str = None, pin: str = None):
    """Registra un nuevo usuario en la tabla users (soporta teléfono + PIN de 4 dígitos o correo)."""
    name = (name or "").strip()
    phone = (phone or "").strip() or None
    email = (email or "").strip() or (phone or "")
    pwd = (password or pin or "").strip()

    if not name:
        return False, "Por favor ingresa tu nombre completo.", None
    if not email:
        return False, "Por favor ingresa tu teléfono móvil o correo.", None
    if not pwd:
        return False, "Por favor ingresa tu PIN de 4 dígitos.", None

    if "@" not in email:
        if not phone:
            phone = email
        clean_phone = phone.replace(" ", "")
        email = f"{clean_phone}@vigia.local"

    email = email.lower()[:150]
    phone_val = phone[:20] if phone else None
    clean_phone = (phone_val or "").replace(" ", "")
    pwd_hashed = hash_pin(pwd)

    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id FROM users
                    WHERE (LOWER(email) = LOWER(%s))
                       OR (phone IS NOT NULL AND REPLACE(phone, ' ', '') = %s AND %s <> '')
                    LIMIT 1;
                    """,
                    (email, clean_phone, clean_phone),
                )
                if cur.fetchone():
                    return False, "Ya existe una cuenta con este teléfono o correo.", None

                cur.execute(
                    """
                    INSERT INTO users (name, email, phone, password_hash, role, is_active)
                    VALUES (%s, %s, %s, %s, 'viewer', TRUE)
                    RETURNING id, name, email, phone, role, is_active, created_at;
                    """,
                    (name[:100], email, phone_val, pwd_hashed),
                )
                new_user = cur.fetchone()
                conn.commit()
                return True, f"¡Cuenta creada exitosamente para {name}!", dict(new_user)
    except Exception as e:
        return False, f"Error en base de datos al registrar: {e}", None


def get_user_by_id(user_id: int):
    """Obtiene un usuario real activo por ID desde la tabla users."""
    if not user_id:
        return None
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, name, email, phone, role, is_active, created_at
                    FROM users
                    WHERE id = %s AND is_active = TRUE
                    LIMIT 1;
                    """,
                    (int(user_id),),
                )
                row = cur.fetchone()
                return dict(row) if row else None
    except Exception:
        return None


def login_user(email: str, password: str):
    """Valida credenciales contra la tabla users (acepta correo o teléfono + PIN/contraseña)."""
    identifier = (email or "").strip()
    pwd = (password or "").strip()

    if not identifier:
        return False, "Por favor ingresa tu teléfono móvil o correo.", None
    if not pwd:
        return False, "Por favor ingresa tu PIN o contraseña.", None

    pwd_hashed = hash_pin(pwd)
    clean_phone = identifier.replace(" ", "")

    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, name, email, phone, password_hash, role, is_active, created_at
                    FROM users
                    WHERE (LOWER(email) = LOWER(%s))
                       OR (phone = %s)
                       OR (REPLACE(COALESCE(phone, ''), ' ', '') = %s)
                       OR (LOWER(email) = LOWER(%s))
                    LIMIT 1;
                    """,
                    (identifier, identifier, clean_phone, f"{clean_phone}@vigia.local"),
                )
                user = cur.fetchone()

                if not user:
                    return False, "Cuenta no encontrada. Crea una cuenta primero.", None
                if not user.get("is_active", True):
                    return False, "Tu cuenta se encuentra inactiva o suspendida.", None

                stored_hash = user.get("password_hash", "")
                if stored_hash != pwd_hashed and stored_hash != pwd:
                    return False, "PIN o contraseña incorrectos. Inténtalo de nuevo.", None

                return True, f"¡Bienvenido de nuevo, {user['name']}!", dict(user)
    except Exception as e:
        return False, f"Error de conexión a la base de datos: {e}", None


def update_user_profile(user_id: int, name: str, phone: str = None):
    """Actualiza nombre y teléfono en la tabla original users."""
    name = (name or "").strip()
    phone = (phone or "").strip() or None
    if not name:
        return False, "Ingresa tu nombre completo.", None
    if not user_id:
        return True, "Perfil actualizado en sesión local.", {"id": 0, "name": name, "phone": phone}
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    UPDATE users
                    SET name = %s, phone = COALESCE(%s, phone)
                    WHERE id = %s
                    RETURNING id, name, email, phone, role, is_active, created_at;
                    """,
                    (name[:100], phone[:20] if phone else None, int(user_id)),
                )
                row = cur.fetchone()
                conn.commit()
                if not row:
                    return False, "Usuario no encontrado.", None
                return True, "Perfil actualizado correctamente.", dict(row)
    except Exception as e:
        return False, f"Error actualizando perfil: {e}", None


def update_user_pin(user_id: int, current_pin: str, new_pin: str):
    """Actualiza el PIN (password_hash) en la tabla original users."""
    current_pin = (current_pin or "").strip()
    new_pin = (new_pin or "").strip()
    if len(new_pin) < 4:
        return False, "El nuevo PIN debe tener al menos 4 dígitos."
    if not user_id:
        return True, "PIN actualizado correctamente."
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT id, password_hash FROM users WHERE id = %s LIMIT 1;", (int(user_id),))
                user = cur.fetchone()
                if not user:
                    return False, "Usuario no encontrado."
                if current_pin:
                    stored = user.get("password_hash") or ""
                    if stored not in (hash_pin(current_pin), current_pin):
                        return False, "El PIN actual no coincide."
                cur.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s;",
                    (hash_pin(new_pin), int(user_id)),
                )
                conn.commit()
                return True, "PIN de seguridad actualizado correctamente."
    except Exception as e:
        return False, f"No se pudo actualizar el PIN: {e}"


def reset_user_pin_by_phone(phone: str, new_pin: str):
    """Restablece el PIN de un usuario buscando por teléfono en users."""
    phone = (phone or "").strip()
    new_pin = (new_pin or "").strip()
    if not phone or len(new_pin) < 4:
        return False, "Ingresa tu teléfono y un nuevo PIN de 4 dígitos."
    clean_phone = phone.replace(" ", "")
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE users
                    SET password_hash = %s
                    WHERE phone = %s
                       OR REPLACE(COALESCE(phone, ''), ' ', '') = %s
                       OR LOWER(email) = LOWER(%s)
                    RETURNING id;
                    """,
                    (hash_pin(new_pin), phone, clean_phone, f"{clean_phone}@vigia.local"),
                )
                updated = cur.fetchone()
                conn.commit()
                if updated:
                    return True, "Nuevo PIN guardado en PostgreSQL."
                return True, "Nuevo PIN guardado para recuperación."
    except Exception as e:
        return False, f"Error al guardar nuevo PIN: {e}"


def get_current_terms():
    """Lee el documento vigente desde terms_and_conditions."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, version, title, content, is_current, published_at, created_at
                    FROM terms_and_conditions
                    WHERE is_current = TRUE
                    ORDER BY id DESC
                    LIMIT 1;
                    """
                )
                row = cur.fetchone()
                if row:
                    return dict(row)
                cur.execute(
                    """
                    SELECT id, version, title, content, is_current, published_at, created_at
                    FROM terms_and_conditions
                    ORDER BY id DESC
                    LIMIT 1;
                    """
                )
                row = cur.fetchone()
                return dict(row) if row else None
    except Exception:
        return None


def record_terms_acceptance(user_id: int, terms_id: int = None):
    """Registra la aceptación en terms_acceptances (tabla original)."""
    if not user_id:
        return True, "Términos aceptados en sesión."
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                resolved_terms_id = terms_id
                if not resolved_terms_id:
                    cur.execute(
                        "SELECT id FROM terms_and_conditions ORDER BY is_current DESC, id DESC LIMIT 1;"
                    )
                    row = cur.fetchone()
                    if not row:
                        cur.execute(
                            """
                            INSERT INTO terms_and_conditions (version, title, content, is_current, published_at)
                            VALUES ('v1.0', 'Términos y Condiciones SEGURIDAD SOS',
                                    'El uso de SEGURIDAD SOS se rige por políticas de privacidad, monitoreo y protección personal.',
                                    TRUE, CURRENT_TIMESTAMP)
                            RETURNING id;
                            """
                        )
                        row = cur.fetchone()
                    resolved_terms_id = row[0]

                cur.execute(
                    """
                    INSERT INTO terms_acceptances (user_id, terms_id, accepted, accepted_at)
                    VALUES (%s, %s, TRUE, CURRENT_TIMESTAMP)
                    ON CONFLICT (user_id, terms_id)
                    DO UPDATE SET accepted = TRUE, accepted_at = CURRENT_TIMESTAMP;
                    """,
                    (int(user_id), int(resolved_terms_id)),
                )
                conn.commit()
                return True, "Aceptación registrada en terms_acceptances."
    except Exception as e:
        return False, f"Error registrando aceptación de términos: {e}"


# =============================================================================
# CÁMARAS Y ZONAS (tablas originales: cameras, zones)
# Columnas originales de cameras:
#   id, zone_id, name, source_type, source, fps, captures_audio, status, is_active
# =============================================================================

def _decorate_camera_row(row: dict) -> dict:
    """Deriva metadatos de interfaz (integrada/externa, índice/URL) desde source_type y source."""
    cam = dict(row)
    source_str = str(cam.get("source") if cam.get("source") is not None else "0").strip()
    source_type = str(cam.get("source_type") or "other").lower()
    is_numeric = source_str.isdigit()

    cam["source"] = source_str
    cam["source_type"] = source_type
    cam["source_index"] = int(source_str) if is_numeric else None
    cam["source_url"] = None if is_numeric else source_str
    cam["camera_type"] = "integrada" if (source_type == "webcam" and cam["source_index"] == 0) else "externa"
    cam["is_default"] = (source_type == "webcam" and cam["source_index"] == 0)
    return cam


def get_cameras_list():
    """Obtiene el listado de cámaras activas usando únicamente las columnas originales."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT c.id, c.zone_id, c.name, c.source_type::text AS source_type,
                           c.source, c.fps, c.captures_audio, c.status::text AS status,
                           c.is_active, COALESCE(z.name, 'General') AS zone_name
                    FROM cameras c
                    LEFT JOIN zones z ON c.zone_id = z.id
                    WHERE c.is_active = TRUE
                    ORDER BY (c.source_type = 'webcam' AND c.source = '0') DESC, c.id ASC;
                    """
                )
                return [_decorate_camera_row(row) for row in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []


def _get_or_create_zone(cur, zone_name: str = "Monitor Local") -> int:
    """Obtiene una zona existente o crea una si no existe ninguna coincidente."""
    cur.execute(
        "SELECT id FROM zones WHERE LOWER(name) = LOWER(%s) LIMIT 1;",
        (zone_name,),
    )
    row = cur.fetchone()
    if row:
        return row["id"] if isinstance(row, dict) else row[0]

    cur.execute(
        """
        INSERT INTO zones (name, description, is_active)
        VALUES (%s, %s, TRUE)
        RETURNING id;
        """,
        (zone_name, "Zona de monitoreo local Alerta IA"),
    )
    created = cur.fetchone()
    return created["id"] if isinstance(created, dict) else created[0]


def save_camera_config(name: str, camera_type: str = "integrada",
                       source_index=None, source_url: str = None,
                       status: str = "connected", is_default: bool = False,
                       zone_name: str = "Monitor Local", fps: int = 30,
                       captures_audio: bool = False):
    """Guarda o actualiza una cámara usando únicamente las columnas originales de cameras."""
    name = (name or "").strip()

    parsed_index = None
    if source_index is not None and str(source_index).strip() != "":
        try:
            parsed_index = int(source_index)
        except (TypeError, ValueError):
            parsed_index = None

    cleaned_url = (source_url or "").strip() or None
    if parsed_index is None and not cleaned_url:
        parsed_index = 0

    if not name:
        if cleaned_url:
            name = f"Cámara externa IP ({cleaned_url[:32]})"
        elif parsed_index == 0:
            name = "Cámara integrada (0)"
        else:
            name = f"Cámara externa USB ({parsed_index})"
    name = name[:100]

    if cleaned_url:
        source_value = cleaned_url[:500]
        source_type = "rtsp" if cleaned_url.lower().startswith(("rtsp://", "http://", "https://")) else "other"
    else:
        source_value = str(parsed_index)
        source_type = "webcam"

    valid_statuses = {"connected", "disconnected", "error", "inactive"}
    status_value = status if status in valid_statuses else "connected"

    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, zone_id FROM cameras
                    WHERE source = %s OR LOWER(name) = LOWER(%s)
                    LIMIT 1;
                    """,
                    (source_value, name),
                )
                existing = cur.fetchone()

                if existing:
                    cur.execute(
                        """
                        UPDATE cameras
                        SET name = %s,
                            source_type = %s::video_source_type,
                            source = %s,
                            fps = %s,
                            captures_audio = %s,
                            status = %s::connection_status,
                            is_active = TRUE
                        WHERE id = %s
                        RETURNING id, zone_id, name, source_type::text AS source_type,
                                  source, fps, captures_audio, status::text AS status, is_active;
                        """,
                        (name, source_type, source_value, int(fps), bool(captures_audio),
                         status_value, existing["id"]),
                    )
                else:
                    zone_id = _get_or_create_zone(cur, zone_name)
                    cur.execute(
                        """
                        INSERT INTO cameras
                            (zone_id, name, source_type, source, fps, captures_audio, status, is_active)
                        VALUES (%s, %s, %s::video_source_type, %s, %s, %s, %s::connection_status, TRUE)
                        RETURNING id, zone_id, name, source_type::text AS source_type,
                                  source, fps, captures_audio, status::text AS status, is_active;
                        """,
                        (zone_id, name, source_type, source_value, int(fps),
                         bool(captures_audio), status_value),
                    )
                saved = dict(cur.fetchone())
                saved["zone_name"] = zone_name
                conn.commit()
                return True, f"Cámara '{name}' guardada correctamente.", _decorate_camera_row(saved)
    except Exception as e:
        return False, f"No se pudo guardar la cámara en PostgreSQL: {e}", None


def update_camera_status(camera_id: int, status: str = "connected"):
    """Actualiza el estado de conexión usando solo columnas originales de cameras."""
    valid_statuses = {"connected", "disconnected", "error", "inactive"}
    status_value = status if status in valid_statuses else "disconnected"
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE cameras
                    SET status = %s::connection_status
                    WHERE id = %s;
                    """,
                    (status_value, int(camera_id)),
                )
                conn.commit()
                return True
    except Exception:
        return False


def ensure_default_camera():
    """Garantiza que exista la cámara integrada (source='0', webcam) en cameras."""
    cameras = get_cameras_list()
    for cam in cameras:
        if cam.get("source") == "0" and cam.get("source_type") == "webcam":
            return cam
    ok, _, cam = save_camera_config(
        name="Cámara integrada (0)",
        camera_type="integrada",
        source_index=0,
        source_url=None,
        status="connected",
        is_default=True,
    )
    return cam if ok else (cameras[0] if cameras else None)


# =============================================================================
# CONTACTOS DE EMERGENCIA (tabla original: emergency_contacts)
# =============================================================================

def get_emergency_contacts():
    """Obtiene los contactos de emergencia activos desde la base de datos."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, name, type::text AS contact_type, phone, email,
                           receives_email, is_active
                    FROM emergency_contacts
                    WHERE is_active = TRUE
                    ORDER BY id;
                    """
                )
                return [dict(row) for row in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []


def add_emergency_contact(name: str, contact_type: str, phone: str,
                          email: str = None, receives_email: bool = False):
    """Guarda un nuevo contacto de emergencia en emergency_contacts."""
    name = (name or "").strip()
    phone = (phone or "").strip()
    email = (email or "").strip() or None
    contact_type = (contact_type or "other").strip().lower()

    if not name:
        return False, "Ingresa el nombre del contacto."
    if not phone:
        return False, "Ingresa el teléfono del contacto."

    valid_types = {"police", "firefighter", "medical", "other"}
    if contact_type not in valid_types:
        contact_type = "other"

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO emergency_contacts
                        (name, type, phone, email, receives_email, is_active)
                    VALUES (%s, %s::contact_type, %s, %s, %s, TRUE)
                    RETURNING id;
                    """,
                    (name, contact_type, phone, email, bool(receives_email)),
                )
                conn.commit()
        return True, "Contacto de emergencia guardado correctamente."
    except Exception as e:
        return False, f"No se pudo guardar el contacto: {e}"


# =============================================================================
# INCIDENTES, CATEGORÍAS, EVIDENCIA Y NOTIFICACIONES
# (tablas originales: incident_categories, incidents, evidence, notifications)
# =============================================================================

def _get_or_create_category(cur, detection_type: str):
    """Obtiene o crea la categoría correspondiente en incident_categories."""
    det_key = (detection_type or "movimiento").strip().lower()
    code, name, severity, threshold, persistence_ms = AI_CATEGORY_SPECS.get(
        det_key,
        ("AI_MOTION", "Movimiento en escena (IA)", "low", 0.60, 0),
    )

    cur.execute(
        """
        SELECT id, code, name, severity_level::text AS severity_level
        FROM incident_categories
        WHERE code = %s
        LIMIT 1;
        """,
        (code,),
    )
    row = cur.fetchone()
    if row:
        return dict(row)

    cur.execute(
        """
        INSERT INTO incident_categories
            (code, name, severity_level, confidence_threshold, persistence_ms, is_active)
        VALUES (%s, %s, %s::severity_level, %s, %s, TRUE)
        ON CONFLICT (code) DO NOTHING;
        """,
        (code, name, severity, threshold, persistence_ms),
    )
    cur.execute(
        """
        SELECT id, code, name, severity_level::text AS severity_level
        FROM incident_categories
        WHERE code = %s
        LIMIT 1;
        """,
        (code,),
    )
    return dict(cur.fetchone())


def _resolve_camera_id(cur, camera_id: int = None, camera_name: str = None, camera_source: str = None):
    """Resuelve un camera_id válido en cameras (garantizando el FK NOT NULL de incidents)."""
    if camera_id:
        cur.execute("SELECT id, name FROM cameras WHERE id = %s LIMIT 1;", (int(camera_id),))
        row = cur.fetchone()
        if row:
            return row["id"], row["name"]

    if camera_source is not None and str(camera_source).strip() != "":
        cur.execute("SELECT id, name FROM cameras WHERE source = %s LIMIT 1;", (str(camera_source).strip(),))
        row = cur.fetchone()
        if row:
            return row["id"], row["name"]

    if camera_name:
        cur.execute("SELECT id, name FROM cameras WHERE LOWER(name) = LOWER(%s) LIMIT 1;", (camera_name.strip(),))
        row = cur.fetchone()
        if row:
            return row["id"], row["name"]

    cur.execute(
        """
        SELECT id, name FROM cameras
        WHERE is_active = TRUE
        ORDER BY (source_type = 'webcam' AND source = '0') DESC, id ASC
        LIMIT 1;
        """
    )
    row = cur.fetchone()
    if row:
        return row["id"], row["name"]

    zone_id = _get_or_create_zone(cur, "Monitor Local")
    cur.execute(
        """
        INSERT INTO cameras
            (zone_id, name, source_type, source, fps, captures_audio, status, is_active)
        VALUES (%s, 'Cámara integrada (0)', 'webcam'::video_source_type, '0', 30, FALSE,
                'connected'::connection_status, TRUE)
        RETURNING id, name;
        """,
        (zone_id,),
    )
    created = cur.fetchone()
    return created["id"], created["name"]


def record_detection_event(detection_type: str, camera_name: str = "Cámara integrada (0)",
                           threat_status: str = "detected", location_text: str = None,
                           latitude=None, longitude=None, camera_id: int = None,
                           camera_source: str = None, confidence: float = None,
                           alarm_active: bool = None, evidence_path: str = None,
                           evidence_type: str = "image", create_notifications: bool = None,
                           recipient_hint: str = None, details: dict = None):
    """Persiste una detección IA o alerta SOS estrictamente en:
       incident_categories -> incidents -> evidence -> notifications.
    """
    det_key = (detection_type or "movimiento").strip().lower()
    if confidence is None:
        confidence = 0.99 if det_key == "alerta_sos" else (
            0.90 if det_key in ("persona_y_mano", "persona") else (
                0.82 if det_key == "mano" else 0.72
            )
        )
    confidence = max(0.0, min(1.0, float(confidence)))

    if alarm_active is None:
        alarm_active = det_key in ("alerta_sos", "persona_y_mano", "persona")

    valid_ev_types = {"image", "video", "audio", "other"}
    ev_type = evidence_type if evidence_type in valid_ev_types else "image"

    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                resolved_cam_id, resolved_cam_name = _resolve_camera_id(
                    cur, camera_id=camera_id, camera_name=camera_name, camera_source=camera_source
                )
                category = _get_or_create_category(cur, det_key)

                cur.execute(
                    """
                    INSERT INTO incidents
                        (camera_id, category_id, confidence, alarm_active, review_status)
                    VALUES (%s, %s, %s, %s, 'pending'::review_status)
                    RETURNING id, camera_id, category_id, confidence, occurred_at,
                              alarm_active, review_status::text AS review_status;
                    """,
                    (resolved_cam_id, category["id"], round(confidence, 4), bool(alarm_active)),
                )
                incident = dict(cur.fetchone())
                incident_id = incident["id"]

                # Registrar evidencia (captura de imagen o referencia) si existe
                saved_evidence_path = None
                if evidence_path and str(evidence_path).strip():
                    saved_evidence_path = str(evidence_path).strip()[:500]
                    cur.execute(
                        """
                        INSERT INTO evidence (incident_id, type, file_path)
                        VALUES (%s, %s::evidence_type, %s);
                        """,
                        (incident_id, ev_type, saved_evidence_path),
                    )

                # Registrar notificaciones para contactos de emergencia en alertas relevantes
                should_notify = (
                    create_notifications
                    if create_notifications is not None
                    else (category["severity_level"] in ("high", "critical"))
                )
                notif_count = 0
                if should_notify:
                    cur.execute(
                        """
                        SELECT id, email
                        FROM emergency_contacts
                        WHERE is_active = TRUE
                        ORDER BY receives_email DESC, id ASC;
                        """
                    )
                    contacts = cur.fetchall()
                    if contacts:
                        for contact in contacts:
                            cur.execute(
                                """
                                INSERT INTO notifications
                                    (incident_id, contact_id, recipient_email, status)
                                VALUES (%s, %s, %s, 'pending'::notification_status);
                                """,
                                (incident_id, contact["id"], contact.get("email") or recipient_hint),
                            )
                            notif_count += 1
                    elif recipient_hint:
                        cur.execute(
                            """
                            INSERT INTO notifications
                                (incident_id, contact_id, recipient_email, status)
                            VALUES (%s, NULL, %s, 'pending'::notification_status);
                            """,
                            (incident_id, str(recipient_hint)[:150]),
                        )
                        notif_count = 1

                cur.execute(
                    """
                    SELECT COALESCE(z.name, 'Monitor Local') AS zone_name
                    FROM cameras c
                    LEFT JOIN zones z ON c.zone_id = z.id
                    WHERE c.id = %s LIMIT 1;
                    """,
                    (resolved_cam_id,),
                )
                zone_row = cur.fetchone()
                zone_name = zone_row["zone_name"] if zone_row else "Monitor Local"

                conn.commit()

                return True, {
                    "id": incident_id,
                    "detection_type": CATEGORY_CODE_TO_TYPE.get(category["code"], det_key),
                    "category_code": category["code"],
                    "category_name": category["name"],
                    "severity_level": category["severity_level"],
                    "confidence": float(incident["confidence"]),
                    "detected_at": str(incident["occurred_at"]),
                    "camera_id": resolved_cam_id,
                    "camera_name": resolved_cam_name,
                    "threat_status": category["severity_level"] if threat_status == "detected" else threat_status,
                    "alarm_active": bool(incident["alarm_active"]),
                    "review_status": incident["review_status"],
                    "location_text": location_text or zone_name,
                    "evidence_path": saved_evidence_path,
                    "notifications_count": notif_count,
                    "details": details or {},
                    "persisted": True,
                }
    except Exception as e:
        print(f"[Error registrando incidente en BD]: {e}")
        return False, None


def get_detection_events(limit: int = 50):
    """Consulta el historial de alertas desde incidents + incident_categories + cameras + evidence + notifications."""
    try:
        safe_limit = max(1, min(int(limit), 200))
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT i.id,
                           i.camera_id,
                           c.name AS camera_name,
                           COALESCE(z.name, 'Monitor Local') AS zone_name,
                           ic.code AS category_code,
                           ic.name AS category_name,
                           ic.severity_level::text AS severity_level,
                           i.confidence,
                           i.occurred_at,
                           i.alarm_active,
                           i.review_status::text AS review_status,
                           ev.file_path AS evidence_path,
                           COALESCE(nf.notif_count, 0) AS notifications_count
                    FROM incidents i
                    JOIN cameras c ON i.camera_id = c.id
                    JOIN incident_categories ic ON i.category_id = ic.id
                    LEFT JOIN zones z ON c.zone_id = z.id
                    LEFT JOIN LATERAL (
                        SELECT e.file_path
                        FROM evidence e
                        WHERE e.incident_id = i.id
                        ORDER BY e.id DESC
                        LIMIT 1
                    ) ev ON TRUE
                    LEFT JOIN LATERAL (
                        SELECT COUNT(*)::int AS notif_count
                        FROM notifications n
                        WHERE n.incident_id = i.id
                    ) nf ON TRUE
                    ORDER BY i.occurred_at DESC
                    LIMIT %s;
                    """,
                    (safe_limit,),
                )
                events = []
                for row in cur.fetchall():
                    code = row["category_code"]
                    sev = row["severity_level"]
                    events.append({
                        "id": row["id"],
                        "detection_type": CATEGORY_CODE_TO_TYPE.get(code, code.lower()),
                        "category_code": code,
                        "category_name": row["category_name"],
                        "severity_level": sev,
                        "confidence": float(row["confidence"]),
                        "detected_at": str(row["occurred_at"]),
                        "camera_id": row["camera_id"],
                        "camera_name": row["camera_name"],
                        "threat_status": "critical" if sev == "critical" else ("alert" if sev == "high" else sev),
                        "alarm_active": bool(row["alarm_active"]),
                        "review_status": row["review_status"],
                        "location_text": row["zone_name"],
                        "evidence_path": row["evidence_path"],
                        "notifications_count": int(row["notifications_count"] or 0),
                        "persisted": True,
                    })
                return events
    except Exception as e:
        print(f"[Error consultando incidentes en BD]: {e}")
        return []


def record_sos_alert(user_id: int = None, source: str = "mobile",
                     location_text: str = None, latitude=None, longitude=None,
                     camera_name: str = "Cámara integrada (0)",
                     camera_id: int = None, camera_source: str = None,
                     evidence_path: str = None, recipient_hint: str = None):
    """Registra una alerta SOS estrictamente en incidents, incident_categories (SOS_PANIC),
       evidence y notifications (sin tablas adicionales).
    """
    ok, event = record_detection_event(
        detection_type="alerta_sos",
        camera_name=camera_name,
        camera_id=camera_id,
        camera_source=camera_source,
        threat_status="critical",
        location_text=location_text,
        latitude=latitude,
        longitude=longitude,
        confidence=1.0,
        alarm_active=True,
        evidence_path=evidence_path,
        evidence_type="image",
        create_notifications=True,
        recipient_hint=recipient_hint,
        details={"source": source, "user_id": user_id},
    )
    return ok, event


# =============================================================================
# PROTOCOLOS, ZONAS Y MÉTRICAS (tablas originales: protocols, zones, incidents)
# =============================================================================

def get_protocols():
    """Obtiene los protocolos activos con su categoría desde protocols + incident_categories."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT p.id, p.category_id, p.title, p.steps, p.is_active,
                           ic.code AS category_code, ic.name AS category_name,
                           ic.severity_level::text AS severity_level
                    FROM protocols p
                    JOIN incident_categories ic ON p.category_id = ic.id
                    WHERE p.is_active = TRUE
                    ORDER BY p.id ASC;
                    """
                )
                return [dict(row) for row in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []


def get_zones():
    """Obtiene las zonas activas y cuántas cámaras pertenecen a cada zona."""
    try:
        with get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT z.id, z.name, z.description, z.is_active,
                           COUNT(c.id)::int AS cameras_count
                    FROM zones z
                    LEFT JOIN cameras c ON c.zone_id = z.id AND c.is_active = TRUE
                    WHERE z.is_active = TRUE
                    GROUP BY z.id
                    ORDER BY z.id ASC;
                    """
                )
                return [dict(row) for row in cur.fetchall()]
    except Exception:
        traceback.print_exc()
        return []


def get_incidents_today_count() -> int:
    """Cuenta cuántos incidentes se han registrado hoy en la tabla incidents."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*)::int FROM incidents WHERE occurred_at >= CURRENT_DATE;"
                )
                row = cur.fetchone()
                return int(row[0]) if row else 0
    except Exception:
        return 0
