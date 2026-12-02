"""
=============================================================================
SERVIDOR PRINCIPAL FLASK - ALERTA IA / VIGÍA SOS (LOCALHOST)
=============================================================================
Sirve:
  - Interfaz web oscura desde web/templates/ y web/static/ en http://localhost:5000
  - Streaming en vivo MJPEG (/video_feed) con detección OpenCV + MediaPipe
  - API REST para la interfaz web y la app móvil Kivy (cámaras, IA, incidentes,
    evidencia, notificaciones, ubicación, WhatsApp, contactos, auth y SOS)

Persiste estrictamente en las 12 tablas originales de PostgreSQL sin alterar
su estructura (cameras, zones, incident_categories, incidents, evidence,
notifications, emergency_contacts, users, etc.).
"""

import atexit
import os
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, Response, jsonify, render_template, request

import db_manager
from vision_detector import VisionSecurityEngine

BASE_DIR = Path(__file__).resolve().parent
EVIDENCE_DIR = BASE_DIR / "evidence_captures"
PORT = int(os.getenv("API_PORT", "5000"))
HOST = os.getenv("API_HOST", "0.0.0.0")

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "web" / "templates"),
    static_folder=str(BASE_DIR / "web" / "static"),
    static_url_path="/static",
)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0

# Estado compartido en memoria (respaldo en tiempo real)
_state_lock = threading.RLock()
_recent_alerts = deque(maxlen=100)
_local_cameras = [
    {
        "id": 1,
        "name": "Cámara integrada (0)",
        "camera_type": "integrada",
        "source_type": "webcam",
        "source": "0",
        "source_index": 0,
        "source_url": None,
        "is_default": True,
        "fps": 30,
        "captures_audio": False,
        "status": "connected",
        "zone_name": "Monitor Local",
    },
    {
        "id": 2,
        "name": "Cámara externa USB (1)",
        "camera_type": "externa",
        "source_type": "webcam",
        "source": "1",
        "source_index": 1,
        "source_url": None,
        "is_default": False,
        "fps": 30,
        "captures_audio": False,
        "status": "disconnected",
        "zone_name": "Monitor Local",
    },
]
_location_state = {
    "active": False,
    "address": "Ubicación en espera (activa GPS en vivo)",
    "latitude": None,
    "longitude": None,
    "updated_at": None,
}
_whatsapp_state = {
    "enabled": bool(os.getenv("WHATSAPP_ALERT_PHONE", "").strip()),
    "phone": os.getenv("WHATSAPP_ALERT_PHONE", "").strip(),
    "status": "Listo para alertas" if os.getenv("WHATSAPP_ALERT_PHONE", "").strip() else "Sin configurar",
    "last_sent": None,
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _save_evidence_snapshot(prefix: str = "ai") -> str | None:
    """Guarda el frame actual como evidencia JPEG y retorna su ruta relativa."""
    try:
        jpeg = vision_engine.get_latest_jpeg()
        if not jpeg:
            return None
        EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:19]
        filename = f"{prefix}_{stamp}.jpg"
        target = EVIDENCE_DIR / filename
        target.write_bytes(jpeg)
        return f"evidence_captures/{filename}"
    except Exception as exc:
        print(f"[Evidencia] No se pudo guardar captura: {exc}")
        return None


def _on_vision_detection_event(event: dict):
    """Callback disparado por VisionSecurityEngine al detectar amenazas.
    Persiste estrictamente en incidents + incident_categories + evidence + notifications.
    """
    with _state_lock:
        loc_addr = _location_state["address"] if _location_state["active"] else None
        loc_lat = _location_state["latitude"] if _location_state["active"] else None
        loc_lng = _location_state["longitude"] if _location_state["active"] else None
        wa_phone = _whatsapp_state["phone"] if _whatsapp_state["enabled"] else None

    det_type = event.get("detection_type", "movimiento")
    evidence_path = _save_evidence_snapshot(prefix=det_type)

    saved_ok, db_event = db_manager.record_detection_event(
        detection_type=det_type,
        camera_name=event.get("camera_name", "Cámara integrada (0)"),
        camera_id=event.get("camera_id"),
        camera_source=str(vision_engine.camera_source),
        threat_status=event.get("threat_status", "detected"),
        location_text=loc_addr,
        latitude=loc_lat,
        longitude=loc_lng,
        evidence_path=evidence_path,
        evidence_type="image",
        recipient_hint=wa_phone,
        details=event.get("details") or {},
    )

    if saved_ok and db_event:
        entry = db_event
    else:
        entry = {
            "id": int(datetime.now().timestamp() * 1000) % 10_000_000,
            "detection_type": det_type,
            "detected_at": _iso_now(),
            "camera_id": event.get("camera_id"),
            "camera_name": event.get("camera_name", "Cámara integrada (0)"),
            "threat_status": event.get("threat_status", "detected"),
            "location_text": loc_addr or "Monitor Local",
            "evidence_path": evidence_path,
            "details": event.get("details") or {},
            "persisted": False,
        }

    with _state_lock:
        _recent_alerts.appendleft(entry)


vision_engine = VisionSecurityEngine(
    initial_source=0,
    on_detection_event=_on_vision_detection_event,
)


def _merge_cameras():
    """Combina cámaras de PostgreSQL con el estado en vivo de la cámara activa."""
    db_cams = db_manager.get_cameras_list()
    active_status = vision_engine.get_status()
    active_source = str(active_status["camera_source"])

    source_list = db_cams if db_cams else list(_local_cameras)
    result = []
    seen_sources = set()

    for cam in source_list:
        item = dict(cam)
        src = str(item.get("source") if item.get("source") is not None else "0")
        seen_sources.add(src)
        item["source"] = src
        item["is_current"] = (src == active_source)
        if item["is_current"]:
            item["status"] = "connected" if active_status["camera_connected"] else (
                "inactive" if not active_status["camera_enabled"] else "disconnected"
            )
        result.append(item)

    if active_source not in seen_sources:
        result.insert(0, {
            "id": active_status.get("camera_id") or 0,
            "name": active_status["camera_name"],
            "camera_type": active_status["camera_type"],
            "source_type": "rtsp" if active_status["camera_url"] else "webcam",
            "source": active_source,
            "source_index": active_status["camera_index"],
            "source_url": active_status["camera_url"],
            "is_default": active_status["camera_index"] == 0,
            "fps": int(active_status["fps"] or 30),
            "status": "connected" if active_status["camera_connected"] else "disconnected",
            "zone_name": "Monitor Local",
            "is_current": True,
        })

    return result


@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    if response.mimetype in ("text/html", "text/css", "application/javascript", "text/javascript"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


# =============================================================================
# RUTAS WEB (DASHBOARD ALERTA IA EN LOCALHOST)
# =============================================================================

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/video_feed")
def video_feed():
    return Response(
        vision_engine.mjpeg_generator(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@app.route("/api/snapshot")
def api_snapshot():
    jpeg = vision_engine.get_latest_jpeg()
    if not jpeg:
        return jsonify({"success": False, "message": "Sin frame disponible"}), 503
    return Response(jpeg, mimetype="image/jpeg", headers={"Cache-Control": "no-cache"})


# =============================================================================
# API DE ESTADO, VISIÓN IA Y MULTICÁMARA
# =============================================================================

@app.route("/api/status", methods=["GET"])
def api_status():
    db_ok, db_msg = db_manager.test_db_connection()
    vision_status = vision_engine.get_status()
    merged_cams = _merge_cameras()
    online_cams = sum(1 for c in merged_cams if c.get("status") == "connected")
    incidents_today = db_manager.get_incidents_today_count() if db_ok else len(_recent_alerts)
    with _state_lock:
        loc = dict(_location_state)
        wa = dict(_whatsapp_state)
        recent_count = len(_recent_alerts)
    return jsonify({
        "service": "SEGURIDAD SOS - Monitoreo de seguridad",
        "server_running": True,
        "database_connected": db_ok,
        "message": db_msg,
        "vision": vision_status,
        "location": loc,
        "whatsapp": wa,
        "recent_alerts_count": recent_count,
        "incidents_today": incidents_today,
        "cameras_online": online_cams,
        "cameras_total": len(merged_cams),
        "timestamp": _iso_now(),
    })


@app.route("/api/detection/status", methods=["GET"])
def api_detection_status():
    return jsonify(vision_engine.get_status())


@app.route("/api/detection/toggle", methods=["POST"])
def api_detection_toggle():
    body = request.get_json(silent=True) or {}
    if "enabled" in body:
        enabled = bool(body["enabled"])
    else:
        enabled = not vision_engine.threat_detection_enabled
    status = vision_engine.set_detection_enabled(enabled)
    return jsonify({
        "success": True,
        "threat_detection_enabled": status["threat_detection_enabled"],
        "status": status,
    })


@app.route("/api/detection/silence", methods=["POST"])
def api_detection_silence():
    status = vision_engine.silence_alarm()
    return jsonify({
        "success": True,
        "message": "Alarma silenciada correctamente.",
        "status": status,
    })


@app.route("/api/camera/toggle", methods=["POST"])
def api_camera_toggle():
    body = request.get_json(silent=True) or {}
    if "enabled" in body:
        enabled = bool(body["enabled"])
    else:
        enabled = not vision_engine.camera_enabled
    status = vision_engine.set_camera_enabled(enabled)
    if vision_engine.camera_id:
        db_manager.update_camera_status(
            vision_engine.camera_id,
            "connected" if enabled else "inactive",
        )
    return jsonify({
        "success": True,
        "camera_enabled": status["camera_enabled"],
        "status": status,
    })


@app.route("/api/cameras", methods=["GET"])
def api_get_cameras():
    return jsonify({
        "cameras": _merge_cameras(),
        "active": vision_engine.get_status(),
    })


@app.route("/api/cameras", methods=["POST"])
def api_save_camera():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    camera_type = (body.get("camera_type") or "externa").strip().lower()
    source_index = body.get("source_index")
    source_url = (body.get("source_url") or "").strip() or None

    ok, msg, saved = db_manager.save_camera_config(
        name=name,
        camera_type=camera_type,
        source_index=source_index,
        source_url=source_url,
        status="disconnected",
    )

    if not saved:
        src = source_url if source_url else str(source_index if source_index is not None else 0)
        saved = {
            "id": len(_local_cameras) + 1,
            "name": name or ("Cámara externa IP" if source_url else f"Cámara ({src})"),
            "camera_type": camera_type,
            "source_type": "rtsp" if source_url else "webcam",
            "source": src,
            "source_index": None if source_url else (int(src) if src.isdigit() else 0),
            "source_url": source_url,
            "is_default": False,
            "fps": 30,
            "status": "disconnected",
            "zone_name": "Monitor Local",
        }
        with _state_lock:
            _local_cameras.append(saved)

    return jsonify({
        "success": True,
        "persisted": ok,
        "message": msg if ok else "Cámara guardada en sesión local.",
        "camera": saved,
        "cameras": _merge_cameras(),
    })


@app.route("/api/cameras/switch", methods=["POST"])
def api_switch_camera():
    body = request.get_json(silent=True) or {}
    source = body.get("source")
    if source is None or str(source).strip() == "":
        source = body.get("source_url") or body.get("source_index", 0)

    name = (body.get("name") or "").strip() or None
    camera_type = (body.get("camera_type") or "").strip().lower() or None
    save_to_db = bool(body.get("save", True))

    status = vision_engine.switch_camera(
        source=source,
        name=name,
        camera_type=camera_type,
        camera_id=body.get("camera_id"),
    )

    saved_cam = None
    if save_to_db:
        ok, _, saved_cam = db_manager.save_camera_config(
            name=status["camera_name"],
            camera_type=status["camera_type"],
            source_index=status["camera_index"],
            source_url=status["camera_url"],
            status="connected" if status["camera_connected"] else "disconnected",
        )
        if ok and saved_cam:
            vision_engine.camera_id = saved_cam["id"]
        else:
            with _state_lock:
                exists = any(str(c["source"]) == str(status["camera_source"]) for c in _local_cameras)
                if not exists:
                    _local_cameras.append({
                        "id": len(_local_cameras) + 1,
                        "name": status["camera_name"],
                        "camera_type": status["camera_type"],
                        "source_type": "rtsp" if status["camera_url"] else "webcam",
                        "source": str(status["camera_source"]),
                        "source_index": status["camera_index"],
                        "source_url": status["camera_url"],
                        "is_default": False,
                        "fps": 30,
                        "status": "connected",
                        "zone_name": "Monitor Local",
                    })

    return jsonify({
        "success": True,
        "message": f"Cámara cambiada a {status['camera_name']}",
        "status": vision_engine.get_status(),
        "camera": saved_cam,
        "cameras": _merge_cameras(),
    })


# =============================================================================
# API DE INCIDENTES/ALERTAS, UBICACIÓN, WHATSAPP, SOS, CONTACTOS Y AUTH
# =============================================================================

@app.route("/api/alerts", methods=["GET"])
def api_get_alerts():
    limit = request.args.get("limit", default=40, type=int)
    db_events = db_manager.get_detection_events(limit=limit)
    if db_events:
        formatted = db_events
    else:
        with _state_lock:
            formatted = list(_recent_alerts)[:limit]

    return jsonify({
        "alerts": formatted,
        "count": len(formatted),
    })


@app.route("/api/location", methods=["GET", "POST"])
def api_location():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        with _state_lock:
            if "active" in body:
                _location_state["active"] = bool(body["active"])
            if "address" in body and body["address"] is not None:
                _location_state["address"] = str(body["address"])[:255]
            if "latitude" in body:
                _location_state["latitude"] = body["latitude"]
            if "longitude" in body:
                _location_state["longitude"] = body["longitude"]
            _location_state["updated_at"] = _iso_now()
            current = dict(_location_state)
        return jsonify({"success": True, "location": current})

    with _state_lock:
        return jsonify({"location": dict(_location_state)})


@app.route("/api/whatsapp", methods=["GET", "POST"])
def api_whatsapp():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        phone = (body.get("phone") or "").strip()
        enabled = bool(body.get("enabled", bool(phone)))
        with _state_lock:
            _whatsapp_state["phone"] = phone
            _whatsapp_state["enabled"] = enabled and bool(phone)
            _whatsapp_state["status"] = (
                f"Activo ({phone})" if _whatsapp_state["enabled"] else "Sin configurar"
            )
            if body.get("mark_sent"):
                _whatsapp_state["last_sent"] = _iso_now()
            current = dict(_whatsapp_state)
        return jsonify({"success": True, "whatsapp": current})

    with _state_lock:
        return jsonify({"whatsapp": dict(_whatsapp_state)})


@app.route("/api/sos", methods=["POST"])
def api_sos():
    body = request.get_json(silent=True) or {}
    user_id = body.get("user_id")
    source = body.get("source", "web")

    with _state_lock:
        loc_addr = body.get("location_text") or (
            _location_state["address"] if _location_state["active"] else None
        )
        loc_lat = body.get("latitude", _location_state["latitude"])
        loc_lng = body.get("longitude", _location_state["longitude"])
        wa_phone = _whatsapp_state["phone"] if _whatsapp_state["enabled"] else None

    evidence_path = _save_evidence_snapshot(prefix="sos")
    recorded, db_event = db_manager.record_sos_alert(
        user_id=user_id,
        source=source,
        location_text=loc_addr,
        latitude=loc_lat,
        longitude=loc_lng,
        camera_name=vision_engine.camera_name,
        camera_id=vision_engine.camera_id,
        camera_source=str(vision_engine.camera_source),
        evidence_path=evidence_path,
        recipient_hint=wa_phone,
    )

    if recorded and db_event:
        entry = db_event
    else:
        entry = {
            "id": int(datetime.now().timestamp() * 1000) % 10_000_000,
            "detection_type": "alerta_sos",
            "category_code": "SOS_PANIC",
            "category_name": "Alerta Botón SOS",
            "detected_at": _iso_now(),
            "camera_id": vision_engine.camera_id,
            "camera_name": vision_engine.camera_name,
            "threat_status": "critical",
            "location_text": loc_addr or "Monitor Local",
            "evidence_path": evidence_path,
            "persisted": False,
        }

    with _state_lock:
        _recent_alerts.appendleft(entry)

    return jsonify({
        "success": True,
        "recorded": recorded,
        "incident": entry,
        "message": (
            "Alerta SOS registrada en incidents, evidence y notifications."
            if recorded
            else "Alerta SOS activada en el monitor local."
        ),
    })


@app.route("/api/contacts", methods=["GET", "POST"])
def api_contacts():
    if request.method == "POST":
        body = request.get_json(silent=True) or {}
        ok, msg = db_manager.add_emergency_contact(
            name=body.get("name", ""),
            contact_type=body.get("contact_type", "other"),
            phone=body.get("phone", ""),
            email=body.get("email"),
            receives_email=bool(body.get("receives_email", False)),
        )
        return jsonify({"success": ok, "message": msg}), (200 if ok else 400)

    return jsonify({"contacts": db_manager.get_emergency_contacts()})


@app.route("/api/protocols", methods=["GET"])
def api_protocols():
    return jsonify({"protocols": db_manager.get_protocols()})


@app.route("/api/zones", methods=["GET"])
def api_zones():
    return jsonify({"zones": db_manager.get_zones()})


DEFAULT_TERMS_SECTIONS = (
    "1. Aceptación de los términos\n"
    "Al registrarte o utilizar la aplicación SEGURIDAD SOS, declaras haber leído, comprendido y "
    "aceptado íntegramente estos Términos y Condiciones. Si no estás de acuerdo con alguna "
    "disposición, no debes completar el registro ni hacer uso del servicio.\n\n"
    "2. Descripción del servicio móvil\n"
    "SEGURIDAD SOS ofrece herramientas de monitoreo local con cámara (OpenCV + MediaPipe), "
    "detección de movimientos bruscos, alertas sonoras, seguimiento de ubicación GPS y envío de "
    "notificaciones SOS a tus contactos de emergencia. Esta aplicación es una herramienta de apoyo "
    "preventivo y no sustituye a los servicios oficiales de emergencia (911).\n\n"
    "3. Cuenta y seguridad\n"
    "Eres responsable de mantener la confidencialidad de tu teléfono registrado y tu PIN de "
    "seguridad de 4 dígitos. Debes proporcionar información veraz para garantizar que tus "
    "contactos de emergencia reciban las alertas correctamente.\n\n"
    "4. Permisos del dispositivo\n"
    "Para operar en tiempo real, SEGURIDAD SOS solicita permisos de cámara (análisis visual de "
    "amenazas), micrófono (medición de nivel de audio para detección de gritos) y ubicación GPS "
    "(compartir tu posición aproximada en caso de alerta SOS). Puedes gestionar o revocar estos "
    "permisos en cualquier momento desde Ajustes > Privacidad y permisos."
)


@app.route("/api/terms", methods=["GET"])
def api_terms():
    terms = db_manager.get_current_terms()
    if not terms:
        terms = {
            "id": 1,
            "version": "v1.0",
            "title": "Términos y Condiciones",
            "subtitle": "Versión móvil · Última actualización: 30/11/2026",
            "content": DEFAULT_TERMS_SECTIONS,
        }
    else:
        terms = dict(terms)
        terms["title"] = terms.get("title") or "Términos y Condiciones"
        terms["subtitle"] = "Versión móvil · Última actualización: 30/11/2026"
        existing = (terms.get("content") or "").strip()
        if "1. Aceptación de los términos" not in existing:
            terms["content"] = (
                f"{DEFAULT_TERMS_SECTIONS}\n\nNotas vigentes ({terms.get('version', 'v1.0')}):\n{existing}"
                if existing
                else DEFAULT_TERMS_SECTIONS
            )
    return jsonify({"terms": terms})


@app.route("/api/terms/accept", methods=["POST"])
def api_terms_accept():
    body = request.get_json(silent=True) or {}
    user_id = body.get("user_id")
    terms_id = body.get("terms_id")
    ok, msg = db_manager.record_terms_acceptance(user_id, terms_id)
    return jsonify({"success": ok, "message": msg})


@app.route("/api/profile/update", methods=["POST"])
def api_profile_update():
    body = request.get_json(silent=True) or {}
    ok, msg, user = db_manager.update_user_profile(
        user_id=body.get("user_id"),
        name=body.get("name", ""),
        phone=body.get("phone"),
    )
    return jsonify({"success": ok, "message": msg, "user": user}), (200 if ok else 400)


@app.route("/api/profile/pin", methods=["POST"])
def api_profile_pin():
    body = request.get_json(silent=True) or {}
    ok, msg = db_manager.update_user_pin(
        user_id=body.get("user_id"),
        current_pin=body.get("current_pin", ""),
        new_pin=body.get("new_pin", ""),
    )
    return jsonify({"success": ok, "message": msg}), (200 if ok else 400)


@app.route("/api/recover/pin", methods=["POST"])
def api_recover_pin():
    body = request.get_json(silent=True) or {}
    ok, msg = db_manager.reset_user_pin_by_phone(
        phone=body.get("phone", ""),
        new_pin=body.get("new_pin", ""),
    )
    return jsonify({"success": ok, "message": msg}), (200 if ok else 400)


@app.route("/api/user/<int:user_id>", methods=["GET"])
def api_get_user(user_id: int):
    user = db_manager.get_user_by_id(user_id)
    if not user:
        return jsonify({"success": False, "user": None}), 404
    return jsonify({"success": True, "user": user})


@app.route("/api/login", methods=["POST"])
def api_login():
    body = request.get_json(silent=True) or {}
    identifier = (body.get("phone") or body.get("email") or body.get("identifier") or "").strip()
    password = (body.get("pin") or body.get("password") or "").strip()

    if not identifier or not password:
        return jsonify({
            "success": False,
            "message": "Ingresa tu teléfono móvil y PIN de 4 dígitos.",
            "user": None,
        }), 400

    db_ok, db_msg = db_manager.test_db_connection()
    if not db_ok:
        return jsonify({
            "success": False,
            "message": f"PostgreSQL no disponible: {db_msg}",
            "user": None,
        }), 503

    success, message, user = db_manager.login_user(identifier, password)
    return jsonify({
        "success": success,
        "message": message,
        "user": user,
        "mode": "postgresql",
    }), (200 if success else 400)


@app.route("/api/register", methods=["POST"])
def api_register():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    phone = (body.get("phone") or "").strip()
    email = (body.get("email") or body.get("identifier") or phone).strip()
    password = (body.get("pin") or body.get("password") or "").strip()

    if not name or not phone or not password:
        return jsonify({
            "success": False,
            "message": "Completa nombre completo, teléfono móvil y PIN de 4 dígitos.",
            "user": None,
        }), 400

    db_ok, db_msg = db_manager.test_db_connection()
    if not db_ok:
        return jsonify({
            "success": False,
            "message": f"PostgreSQL no disponible: {db_msg}",
            "user": None,
        }), 503

    success, message, user = db_manager.register_user(name, email, phone, password)
    if success and user and user.get("id"):
        db_manager.record_terms_acceptance(user["id"])
    return jsonify({
        "success": success,
        "message": message,
        "user": user,
        "mode": "postgresql",
    }), (200 if success else 400)


@app.route("/api/logout", methods=["POST"])
def api_logout():
    return jsonify({"success": True, "message": "Sesión cerrada correctamente."})


# =============================================================================
# ARRANQUE DEL SERVIDOR
# =============================================================================

def bootstrap():
    try:
        ok, msg = db_manager.test_db_connection()
        print(f"[BD] {msg}")
        if ok:
            cam = db_manager.ensure_default_camera()
            if cam:
                vision_engine.camera_id = cam["id"]
        else:
            print("[BD] Modo local activo: configura .env para persistir en PostgreSQL.")
    except Exception as exc:
        print(f"[BD AVISO] Base de datos no disponible ({exc}). Continuando en modo local.")

    vision_engine.start()
    atexit.register(vision_engine.stop)


def run(port: int = PORT):
    bootstrap()
    print("============================================================")
    print("  SEGURIDAD SOS - MONITOREO DE SEGURIDAD LOCAL (Flask + OpenCV + MediaPipe)")
    print(f"  Interfaz Web: http://localhost:{port}")
    print(f"  Stream Video: http://localhost:{port}/video_feed")
    print(f"  Base de Datos: PostgreSQL '{db_manager.DB_CONFIG['dbname']}' "
          f"({db_manager.DB_CONFIG['host']}:{db_manager.DB_CONFIG['port']})")
    print("============================================================")
    app.run(host=HOST, port=port, debug=False, threaded=True, use_reloader=False)


if __name__ == "__main__":
    run()
