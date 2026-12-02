"""
=============================================================================
MÓDULO DE VISIÓN POR COMPUTADORA (OpenCV + MediaPipe) - SEGURIDAD SOS
=============================================================================
Gestiona la captura multicámara (integrada índice 0 con cv2.CAP_DSHOW en
Windows, USB externa 1/2 o IP/RTSP) y realiza detección en tiempo real de:
  - Movimiento en escena (OpenCV background/frame diff + contornos)
  - Personas con esqueleto/puntos clave y recuadro (MediaPipe PoseLandmarker)
  - Manos con esqueleto/puntos clave y recuadro (MediaPipe HandLandmarker)
  - Detección de movimiento anormal / brusco / posible violencia o forcejeo
    mediante velocidad de landmarks de MediaPipe + picos bruscos en OpenCV,
    activando threat_detected=True y aviso rojo sobre el video.
"""

import math
import os
import platform
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

try:
    import mediapipe as mp
except ImportError:
    mp = None

from action_analyzer import BiomechanicalActionAnalyzer, THRESHOLDS


BASE_DIR = Path(__file__).resolve().parent
MODELS_DIR = BASE_DIR / "models"

MODEL_URLS = {
    "hand_landmarker.task": (
        "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
        "hand_landmarker/float16/1/hand_landmarker.task"
    ),
    "pose_landmarker_lite.task": (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
        "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
    ),
}

# Landmarks clave para medir velocidad de extremidades/cuerpo en MediaPipe Pose
# (0=nariz, 11/12=hombros, 13/14=codos, 15/16=muñecas)
VELOCITY_POSE_INDICES = (0, 11, 12, 13, 14, 15, 16)


def _ensure_model_file(filename: str) -> Path | None:
    """Devuelve la ruta al modelo .task, descargándolo si aún no existe."""
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    target = MODELS_DIR / filename
    if target.is_file() and target.stat().st_size > 1024:
        return target

    url = MODEL_URLS.get(filename)
    if not url:
        return None
    try:
        urllib.request.urlretrieve(url, str(target))
        if target.is_file() and target.stat().st_size > 1024:
            return target
    except Exception as exc:
        print(f"[Vision] No se pudo descargar modelo {filename}: {exc}")
    return None


class VisionSecurityEngine:
    """Motor en segundo plano de captura multicámara, MediaPipe y detección de violencia."""

    def __init__(self, initial_source=0, on_detection_event=None):
        self._lock = threading.RLock()
        self._running = False
        self._thread = None
        self._cap = None

        # Configuración de cámara activa (inicia encendida en integrada índice 0)
        self.camera_enabled = True
        self.camera_connected = False
        self.camera_source = initial_source
        self.camera_index = 0 if isinstance(initial_source, int) else None
        self.camera_url = None if isinstance(initial_source, int) else str(initial_source)
        self.camera_type = "integrada"
        self.camera_name = "Cámara integrada (0)"
        self.camera_id = None
        self._pending_switch = True

        # Control de detección de amenazas y violencia
        self.threat_detection_enabled = True
        self.persons_detected = 0
        self.hands_detected = 0
        self.motion_detected = False
        self.motion_level = 0.0
        self.landmark_velocity = 0.0
        self.violence_score = 0.0
        self.brusquedad_pct = 0.0
        self.brusquedad_threshold = 65
        self.threat_detected = False      # True ante movimiento brusco/violencia o forcejeo
        self.threat_active = False        # Alias compatible para UI/Kivy
        self.threat_reason = ""
        self.threat_summary = "Escena segura · monitoreando"
        self.fps = 0.0
        self.last_error = None
        self.mediapipe_backend = "inicializando"

        # Analizador biomecánico, trayectorias, relación espacial y clasificador temporal
        self._action_analyzer = BiomechanicalActionAnalyzer()
        self.action_class = "normal"
        self.action_confidence = 1.0
        self.action_probs = {"normal": 1.0, "saludo": 0.0, "ataque": 0.0}
        self.max_linear_vel = 0.0
        self.max_acceleration = 0.0
        self.max_jerk = 0.0
        self.max_angular_velocity = 0.0
        self.max_angular_acc = 0.0
        self.trajectory_straightness = 0.0
        self.horizontal_oscillations = 0
        self.interperson_distance = 5.0
        self.aggression_vector_score = 0.0
        self.bbox_overlap = 0.0

        # Estado interno de movimiento y velocidad de landmarks
        self._bg_gray = None
        self._prev_motion_level = 0.0
        self._prev_pose_pts = None
        self._prev_hand_centroids = None
        self._prev_kinematics_ts = 0.0
        self._burst_streak = 0
        self._abrupt_streak = 0
        self._threat_hold_until = 0.0
        self._silence_cooldown_until = 0.0
        self._warmup_until = 0.0

        # Callback para registrar eventos en PostgreSQL (incidents/evidence/notifications)
        self._on_detection_event = on_detection_event
        self._last_event_time = 0.0
        self._event_cooldown_sec = 8.0

        # Último frame codificado JPEG para clientes MJPEG concurrentes
        self._latest_jpeg = None
        self._frame_seq = 0
        self._last_reconnect_try = 0.0

        # Motores MediaPipe / OpenCV
        self._mp_mode = None
        self._hand_landmarker = None
        self._pose_landmarker = None
        self._hand_connections = []
        self._pose_connections = []
        self._mp_hands_sol = None
        self._mp_pose_sol = None
        self._hog = None

        self._init_detectors()
        self._latest_jpeg = self._encode_jpeg(
            self._build_status_frame(
                "INICIANDO CAMARA...",
                "Abriendo camara integrada (indice 0)",
                accent=(238, 211, 34),
            )
        )

    # ------------------------------------------------------------------ init
    def _init_detectors(self):
        self._hog = cv2.HOGDescriptor()
        self._hog.setSVMDetector(cv2.HOGDescriptor_getDefaultPeopleDetector())

        if mp is None:
            self._mp_mode = "opencv_fallback"
            self.mediapipe_backend = "OpenCV HOG (MediaPipe no instalado)"
            return

        if hasattr(mp, "tasks"):
            try:
                from mediapipe.tasks import python as mp_python
                from mediapipe.tasks.python import vision as mp_vision

                hand_model = _ensure_model_file("hand_landmarker.task")
                pose_model = _ensure_model_file("pose_landmarker_lite.task")

                if hand_model:
                    hand_opts = mp_vision.HandLandmarkerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(hand_model)),
                        running_mode=mp_vision.RunningMode.IMAGE,
                        num_hands=4,
                        min_hand_detection_confidence=0.45,
                        min_hand_presence_confidence=0.45,
                        min_tracking_confidence=0.45,
                    )
                    self._hand_landmarker = mp_vision.HandLandmarker.create_from_options(hand_opts)
                    self._hand_connections = [
                        (c.start, c.end)
                        for c in mp_vision.HandLandmarksConnections.HAND_CONNECTIONS
                    ]

                if pose_model:
                    pose_opts = mp_vision.PoseLandmarkerOptions(
                        base_options=mp_python.BaseOptions(model_asset_path=str(pose_model)),
                        running_mode=mp_vision.RunningMode.IMAGE,
                        num_poses=4,
                        min_pose_detection_confidence=0.45,
                        min_pose_presence_confidence=0.45,
                        min_tracking_confidence=0.45,
                    )
                    self._pose_landmarker = mp_vision.PoseLandmarker.create_from_options(pose_opts)
                    self._pose_connections = [
                        (c.start, c.end)
                        for c in mp_vision.PoseLandmarksConnections.POSE_LANDMARKS
                    ]

                if self._hand_landmarker or self._pose_landmarker:
                    self._mp_mode = "tasks"
                    loaded = []
                    if self._pose_landmarker:
                        loaded.append("Pose")
                    if self._hand_landmarker:
                        loaded.append("Hands")
                    self.mediapipe_backend = f"MediaPipe Tasks ({' + '.join(loaded)})"
                    print(f"[Vision] Motor activo: {self.mediapipe_backend}")
                    return
            except Exception as exc:
                print(f"[Vision] Error iniciando MediaPipe Tasks: {exc}")

        if hasattr(mp, "solutions"):
            try:
                self._mp_hands_sol = mp.solutions.hands.Hands(
                    static_image_mode=False,
                    max_num_hands=4,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
                self._mp_pose_sol = mp.solutions.pose.Pose(
                    static_image_mode=False,
                    model_complexity=0,
                    min_detection_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
                self._mp_mode = "solutions"
                self.mediapipe_backend = "MediaPipe Solutions (Pose + Hands)"
                return
            except Exception as exc:
                print(f"[Vision] Error iniciando MediaPipe Solutions: {exc}")

        self._mp_mode = "opencv_fallback"
        self.mediapipe_backend = "OpenCV HOG + Movimiento"

    # ------------------------------------------------------------- lifecycle
    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._thread = threading.Thread(
                target=self._capture_loop, name="VisionSecurityLoop", daemon=True
            )
            self._thread.start()

    def stop(self):
        with self._lock:
            self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._release_capture()
        try:
            if self._hand_landmarker:
                self._hand_landmarker.close()
            if self._pose_landmarker:
                self._pose_landmarker.close()
        except Exception:
            pass

    # --------------------------------------------------------------- control
    def _reset_kinematics(self):
        self._bg_gray = None
        self._prev_motion_level = 0.0
        self._prev_pose_pts = None
        self._prev_hand_centroids = None
        self._prev_kinematics_ts = 0.0
        self._burst_streak = 0
        self._abrupt_streak = 0
        self._threat_hold_until = 0.0
        self._silence_cooldown_until = 0.0
        self._warmup_until = 0.0
        self.brusquedad_pct = 0.0
        self._action_analyzer.reset()
        self.action_class = "normal"
        self.action_confidence = 1.0
        self.action_probs = {"normal": 1.0, "saludo": 0.0, "ataque": 0.0}
        self.max_linear_vel = 0.0
        self.max_acceleration = 0.0
        self.max_jerk = 0.0
        self.max_angular_velocity = 0.0
        self.max_angular_acc = 0.0
        self.trajectory_straightness = 0.0
        self.horizontal_oscillations = 0
        self.interperson_distance = 5.0
        self.aggression_vector_score = 0.0
        self.bbox_overlap = 0.0

    def silence_alarm(self) -> dict:
        """Libera la retención (latch) de threat_detected y silencia la alarma activa."""
        with self._lock:
            now = time.time()
            self._threat_hold_until = 0.0
            self._silence_cooldown_until = now + 2.0
            self._burst_streak = 0
            self._abrupt_streak = 0
            self._action_analyzer._attack_streak = 0
            self.threat_detected = False
            self.threat_active = False
            self.threat_reason = ""
            self.brusquedad_pct = 0.0
            self.violence_score = 0.0
            self.threat_summary = "Alarma silenciada · monitoreando"
        return self.get_status()

    def set_detection_enabled(self, enabled: bool) -> dict:
        with self._lock:
            self.threat_detection_enabled = bool(enabled)
            if not self.threat_detection_enabled:
                self.persons_detected = 0
                self.hands_detected = 0
                self.motion_detected = False
                self.motion_level = 0.0
                self.landmark_velocity = 0.0
                self.violence_score = 0.0
                self.threat_detected = False
                self.threat_active = False
                self.threat_reason = ""
                self.threat_summary = "Detección de amenazas detenida"
                self._reset_kinematics()
            else:
                self.threat_summary = "Monitoreo activo · sin amenazas"
        return self.get_status()

    def set_camera_enabled(self, enabled: bool) -> dict:
        with self._lock:
            self.camera_enabled = bool(enabled)
            self._pending_switch = True
            if not self.camera_enabled:
                self.camera_connected = False
                self.persons_detected = 0
                self.hands_detected = 0
                self.motion_detected = False
                self.motion_level = 0.0
                self.landmark_velocity = 0.0
                self.violence_score = 0.0
                self.threat_detected = False
                self.threat_active = False
                self.threat_reason = ""
                self._reset_kinematics()
        return self.get_status()

    def switch_camera(self, source, name: str = None, camera_type: str = None,
                      camera_id: int = None) -> dict:
        parsed_index = None
        parsed_url = None
        raw = str(source).strip() if source is not None else "0"

        if raw.isdigit():
            parsed_index = int(raw)
            resolved_source = parsed_index
        elif raw.lower().startswith(("rtsp://", "http://", "https://")):
            parsed_url = raw
            resolved_source = parsed_url
        else:
            try:
                parsed_index = int(raw)
                resolved_source = parsed_index
            except ValueError:
                parsed_url = raw
                resolved_source = parsed_url

        if camera_type in ("integrada", "externa"):
            resolved_type = camera_type
        else:
            resolved_type = "integrada" if (parsed_index == 0 and not parsed_url) else "externa"

        if name and name.strip():
            resolved_name = name.strip()
        elif parsed_url:
            resolved_name = f"Cámara externa IP ({parsed_url[:28]})"
        elif parsed_index == 0:
            resolved_name = "Cámara integrada (0)"
        else:
            resolved_name = f"Cámara externa USB ({parsed_index})"

        with self._lock:
            self.camera_source = resolved_source
            self.camera_index = parsed_index
            self.camera_url = parsed_url
            self.camera_type = resolved_type
            self.camera_name = resolved_name
            self.camera_id = camera_id
            self.camera_enabled = True
            self.last_error = None
            self._reset_kinematics()
            self._pending_switch = True

        return self.get_status()

    def get_status(self) -> dict:
        with self._lock:
            if not self.camera_enabled:
                status_text = "Cámara apagada"
            elif not self.camera_connected:
                status_text = f"Conectando con {self.camera_name}..."
            elif not self.threat_detection_enabled:
                status_text = "Detección de amenazas detenida"
            elif self.threat_detected:
                status_text = f"¡AMENAZA DETECTADA! {self.threat_reason}"
            elif self.action_class == "saludo":
                status_text = "Saludo detectado · movimiento cotidiano seguro"
            else:
                status_text = "Detección biomecánica y temporal activa"

            return {
                "camera_enabled": self.camera_enabled,
                "camera_connected": self.camera_connected,
                "camera_id": self.camera_id,
                "camera_name": self.camera_name,
                "camera_type": self.camera_type,
                "camera_source": str(self.camera_source),
                "camera_index": self.camera_index,
                "camera_url": self.camera_url,
                "threat_detection_enabled": self.threat_detection_enabled,
                "status_text": status_text,
                "persons_detected": self.persons_detected,
                "hands_detected": self.hands_detected,
                "motion_detected": self.motion_detected,
                "motion_level": round(self.motion_level, 1),
                "landmark_velocity": round(self.landmark_velocity, 2),
                "violence_score": round(self.violence_score, 1),
                "brusquedad_pct": int(round(self.brusquedad_pct)),
                "brusquedad_threshold": int(self.brusquedad_threshold),
                "threat_detected": self.threat_detected,
                "threat_active": self.threat_active,
                "threat_reason": self.threat_reason,
                "threat_summary": self.threat_summary,
                "action_class": self.action_class,
                "action_confidence": round(self.action_confidence, 3),
                "action_probs": dict(self.action_probs),
                "max_linear_vel": round(self.max_linear_vel, 2),
                "max_acceleration": round(self.max_acceleration, 2),
                "max_jerk": round(self.max_jerk, 1),
                "max_angular_velocity": round(self.max_angular_velocity, 1),
                "max_angular_acc": round(self.max_angular_acc, 1),
                "trajectory_straightness": round(self.trajectory_straightness, 2),
                "horizontal_oscillations": int(self.horizontal_oscillations),
                "interperson_distance": round(self.interperson_distance, 2),
                "aggression_vector_score": round(self.aggression_vector_score, 2),
                "bbox_overlap": round(self.bbox_overlap, 2),
                "model_loaded": self._action_analyzer.model.loaded,
                "model_val_accuracy": round(self._action_analyzer.model.val_accuracy * 100.0, 1),
                "thresholds": self._action_analyzer.last_result.get("thresholds", {}),
                "fps": round(self.fps, 1),
                "mediapipe_backend": self.mediapipe_backend,
                "last_error": self.last_error,
            }

    def get_latest_jpeg(self) -> bytes:
        with self._lock:
            return self._latest_jpeg

    def mjpeg_generator(self):
        last_seq = -1
        while True:
            with self._lock:
                frame_bytes = self._latest_jpeg
                seq = self._frame_seq

            if frame_bytes is not None and seq != last_seq:
                last_seq = seq
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
                )
            else:
                time.sleep(0.03)

    # ---------------------------------------------------------- capture loop
    def _release_capture(self):
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None

    def _try_open_local_index(self, index: int):
        """Abre cámara local en Windows con cv2.CAP_DSHOW primero y fallback a cv2.VideoCapture(index)."""
        backends = []
        if platform.system() == "Windows":
            backends = [cv2.CAP_DSHOW, cv2.CAP_ANY]
        else:
            backends = [cv2.CAP_ANY]

        for backend in backends:
            cap = None
            try:
                cap = cv2.VideoCapture(index, backend) if backend != cv2.CAP_ANY else cv2.VideoCapture(index)
                if not cap or not cap.isOpened():
                    if cap:
                        cap.release()
                    continue

                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)
                cap.set(cv2.CAP_PROP_FPS, 30)
                cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

                # Verificar que entregue al menos un frame real (evita pantalla negra DSHOW)
                ok_frame = False
                for _ in range(5):
                    ret, test_frame = cap.read()
                    if ret and test_frame is not None and test_frame.size > 0:
                        ok_frame = True
                        break
                    time.sleep(0.05)

                if ok_frame:
                    return cap
                cap.release()
            except Exception as exc:
                self.last_error = str(exc)
                if cap:
                    cap.release()
        return None

    def _open_capture(self, source):
        self._release_capture()
        cap = None
        try:
            if isinstance(source, int):
                cap = self._try_open_local_index(source)
            else:
                os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"
                cap = cv2.VideoCapture(str(source), cv2.CAP_FFMPEG)
                if not cap.isOpened():
                    cap.release()
                    cap = cv2.VideoCapture(str(source))
        except Exception as exc:
            self.last_error = str(exc)
            cap = None

        if cap is not None and cap.isOpened():
            self._cap = cap
            with self._lock:
                self.camera_connected = True
                self.last_error = None
                self._warmup_until = time.time() + 3.0
                self._burst_streak = 0
                self._threat_hold_until = 0.0
                self.threat_detected = False
                self.threat_active = False
            print(f"[Vision] Cámara abierta correctamente: {source}")
            return True

        if cap is not None:
            cap.release()
        with self._lock:
            self.camera_connected = False
            self.last_error = f"No se pudo abrir la cámara ({source}). Verifica conexión o permisos."
        return False

    def _capture_loop(self):
        prev_time = time.time()
        while True:
            with self._lock:
                if not self._running:
                    break
                cam_enabled = self.camera_enabled
                need_switch = self._pending_switch
                target_source = self.camera_source
                cam_name = self.camera_name
                detection_on = self.threat_detection_enabled

            if not cam_enabled:
                if self._cap is not None:
                    self._release_capture()
                with self._lock:
                    self._pending_switch = False
                    self.camera_connected = False
                    self.fps = 0.0
                placeholder = self._build_status_frame(
                    "CAMARA APAGADA",
                    "Presiona 'Encender camara' para reanudar el video en vivo",
                    accent=(238, 211, 34),
                )
                self._publish_frame(placeholder)
                time.sleep(0.25)
                continue

            if need_switch:
                with self._lock:
                    self._pending_switch = False
                self._open_capture(target_source)
                self._last_reconnect_try = time.time()

            if self._cap is None or not self._cap.isOpened():
                now = time.time()
                if now - self._last_reconnect_try >= 2.5:
                    self._last_reconnect_try = now
                    self._open_capture(target_source)

                placeholder = self._build_status_frame(
                    "SIN SENAL DE CAMARA",
                    f"Fuente: {cam_name} ({target_source}) | Reintentando...",
                    accent=(89, 22, 225),
                )
                self._publish_frame(placeholder)
                time.sleep(0.30)
                continue

            ret, frame = self._cap.read()
            if not ret or frame is None:
                with self._lock:
                    self.camera_connected = False
                    self.last_error = f"Pérdida de señal en {cam_name}"
                self._release_capture()
                time.sleep(0.15)
                continue

            h, w = frame.shape[:2]
            if w > 960:
                scale = 960.0 / w
                frame = cv2.resize(frame, (960, int(h * scale)))

            if detection_on:
                annotated = self._process_detections(frame)
            else:
                annotated = self._draw_paused_hud(frame)

            now = time.time()
            dt = max(now - prev_time, 1e-4)
            prev_time = now
            with self._lock:
                self.fps = (self.fps * 0.8) + ((1.0 / dt) * 0.2) if self.fps > 0 else (1.0 / dt)
                self.camera_connected = True

            self._publish_frame(annotated)
            time.sleep(0.01)

        self._release_capture()

    def _publish_frame(self, frame_bgr):
        jpeg = self._encode_jpeg(frame_bgr)
        if jpeg is not None:
            with self._lock:
                self._latest_jpeg = jpeg
                self._frame_seq += 1

    @staticmethod
    def _encode_jpeg(frame_bgr, quality: int = 82) -> bytes | None:
        ok, buf = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        return buf.tobytes() if ok else None

    # ------------------------------------------------------------ detections
    def _detect_motion(self, frame_bgr):
        h, w = frame_bgr.shape[:2]
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        gray = cv2.GaussianBlur(gray, (21, 21), 0)

        if self._bg_gray is None or self._bg_gray.shape != gray.shape:
            self._bg_gray = gray.astype("float")
            return False, 0.0, []

        cv2.accumulateWeighted(gray, self._bg_gray, 0.28)
        delta = cv2.absdiff(gray, cv2.convertScaleAbs(self._bg_gray))
        thresh = cv2.threshold(delta, 30, 255, cv2.THRESH_BINARY)[1]
        thresh = cv2.dilate(thresh, None, iterations=2)

        contours, _ = cv2.findContours(thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        moved_area = 0.0
        min_area = max(1400, int(w * h * 0.008))

        for cnt in contours:
            area = cv2.contourArea(cnt)
            if area < min_area:
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            boxes.append((x, y, x + bw, y + bh))
            moved_area += area

        motion_pct = min(100.0, (moved_area / float(w * h)) * 100.0 * 2.2)
        return len(boxes) > 0, motion_pct, boxes

    def _compute_kinematics_velocity(self, pose_landmarks_list, hand_landmarks_list, now: float) -> float:
        """Calcula velocidad máxima normalizada/seg de extremidades (Pose) y manos (Hands)."""
        dt = now - self._prev_kinematics_ts if self._prev_kinematics_ts > 0 else 0.0
        max_vel = 0.0

        # 1. Velocidad de articulaciones superiores (muñecas, codos, hombros, cabeza)
        curr_pose_pts = {}
        if pose_landmarks_list:
            first_pose = pose_landmarks_list[0]
            for idx in VELOCITY_POSE_INDICES:
                if idx < len(first_pose):
                    lm = first_pose[idx]
                    vis = getattr(lm, "visibility", 1.0)
                    if vis is None or vis >= 0.35:
                        curr_pose_pts[idx] = (float(lm.x), float(lm.y))

        if dt >= 0.02 and dt <= 0.6 and self._prev_pose_pts and curr_pose_pts:
            for idx, (cx, cy) in curr_pose_pts.items():
                if idx in self._prev_pose_pts:
                    px, py = self._prev_pose_pts[idx]
                    dist = math.hypot(cx - px, cy - py)
                    vel = dist / dt
                    if vel > max_vel:
                        max_vel = vel

        # 2. Velocidad de centroides de manos
        curr_hand_centroids = []
        for hlm in hand_landmarks_list:
            if hlm:
                xs = [float(lm.x) for lm in hlm]
                ys = [float(lm.y) for lm in hlm]
                curr_hand_centroids.append((sum(xs) / len(xs), sum(ys) / len(ys)))

        if dt >= 0.02 and dt <= 0.6 and self._prev_hand_centroids and curr_hand_centroids:
            for (cx, cy) in curr_hand_centroids:
                nearest = min(
                    math.hypot(cx - px, cy - py) for (px, py) in self._prev_hand_centroids
                )
                vel = nearest / dt
                if vel > max_vel:
                    max_vel = vel

        self._prev_pose_pts = curr_pose_pts if curr_pose_pts else None
        self._prev_hand_centroids = curr_hand_centroids if curr_hand_centroids else None
        self._prev_kinematics_ts = now
        return max_vel

    def _process_detections(self, frame_bgr):
        output = frame_bgr.copy()
        now = time.time()

        # 1. Movimiento en escena
        motion_found, motion_pct, motion_boxes = self._detect_motion(output)
        motion_spike = max(0.0, motion_pct - self._prev_motion_level)
        self._prev_motion_level = motion_pct

        for (x1, y1, x2, y2) in motion_boxes[:5]:
            cv2.rectangle(output, (x1, y1), (x2, y2), (0, 196, 255), 2)
            self._draw_label(output, "MOVIMIENTO", x1, max(22, y1 - 6), (0, 165, 230))

        # 2. Personas y Manos (MediaPipe)
        persons_count = 0
        hands_count = 0
        pose_landmarks_list = []
        hand_landmarks_list = []

        if self._mp_mode == "tasks":
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

            if self._pose_landmarker is not None:
                try:
                    pose_res = self._pose_landmarker.detect(mp_image)
                    if pose_res and pose_res.pose_landmarks:
                        pose_landmarks_list = pose_res.pose_landmarks
                        for idx, landmarks in enumerate(pose_res.pose_landmarks, start=1):
                            persons_count += 1
                            self._draw_landmarks_and_box(
                                output,
                                landmarks,
                                self._pose_connections,
                                box_color=(238, 211, 34),    # Cian #22D3EE en BGR
                                joint_color=(255, 240, 100),
                                line_color=(210, 190, 20),
                                label=f"PERSONA #{idx}",
                                padding=18,
                            )
                except Exception as exc:
                    print(f"[Vision] Error PoseLandmarker: {exc}")

            if self._hand_landmarker is not None:
                try:
                    hand_res = self._hand_landmarker.detect(mp_image)
                    if hand_res and hand_res.hand_landmarks:
                        hand_landmarks_list = hand_res.hand_landmarks
                        for idx, landmarks in enumerate(hand_res.hand_landmarks):
                            hands_count += 1
                            hand_tag = f"MANO #{idx + 1}"
                            if hand_res.handedness and idx < len(hand_res.handedness):
                                cat = hand_res.handedness[idx][0].category_name
                                hand_tag = "MANO DER" if cat == "Right" else "MANO IZQ"
                            self._draw_landmarks_and_box(
                                output,
                                landmarks,
                                self._hand_connections,
                                box_color=(89, 22, 225),     # Rosa #E11659 en BGR
                                joint_color=(238, 211, 34),
                                line_color=(120, 50, 235),
                                label=hand_tag,
                                padding=14,
                            )
                except Exception as exc:
                    print(f"[Vision] Error HandLandmarker: {exc}")

        elif self._mp_mode == "solutions":
            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            pose_res = self._mp_pose_sol.process(rgb)
            if pose_res.pose_landmarks:
                persons_count = 1
                pose_landmarks_list = [pose_res.pose_landmarks.landmark]
                self._draw_landmarks_and_box(
                    output,
                    pose_res.pose_landmarks.landmark,
                    list(mp.solutions.pose.POSE_CONNECTIONS),
                    box_color=(238, 211, 34),
                    joint_color=(255, 240, 100),
                    line_color=(210, 190, 20),
                    label="PERSONA #1",
                    padding=18,
                )

            hand_res = self._mp_hands_sol.process(rgb)
            if hand_res.multi_hand_landmarks:
                for idx, hlm in enumerate(hand_res.multi_hand_landmarks, start=1):
                    hands_count += 1
                    hand_landmarks_list.append(hlm.landmark)
                    self._draw_landmarks_and_box(
                        output,
                        hlm.landmark,
                        list(mp.solutions.hands.HAND_CONNECTIONS),
                        box_color=(89, 22, 225),
                        joint_color=(238, 211, 34),
                        line_color=(120, 50, 235),
                        label=f"MANO #{idx}",
                        padding=14,
                    )
        else:
            rects, _ = self._hog.detectMultiScale(
                frame_bgr, winStride=(8, 8), padding=(8, 8), scale=1.06
            )
            for idx, (x, y, bw, bh) in enumerate(rects, start=1):
                persons_count += 1
                cv2.rectangle(output, (x, y), (x + bw, y + bh), (238, 211, 34), 2)
                self._draw_label(output, f"PERSONA #{idx}", x, max(22, y - 6), (238, 211, 34))

        # 3. Análisis biomecánico, seguimiento de trayectorias de extremidades,
        #    mapeo espacial multipersona e inferencia temporal (16 fotogramas):
        #    - Medidor unificado de Brusquedad (0-100%, umbral calibrado = 65%).
        #    - Saludos ('saludo') y movimientos cotidianos amortiguados -> cero falsos positivos.
        #    - Golpes/forcejeos reales sostenidos 2-3 frames -> threat_detected=True con latch 6s.
        action_res = self._action_analyzer.analyze_frame(pose_landmarks_list, motion_pct, now)
        action_cls = action_res["action_class"]
        action_conf = action_res["action_confidence"]
        action_probs = action_res["action_probs"]

        raw_vel = self._compute_kinematics_velocity(pose_landmarks_list, hand_landmarks_list, now)
        velocity = max(action_res["max_linear_vel"], raw_vel)

        # Dibujar trayectorias de extremidades, relaciones espaciales y vectores de agresión
        self._draw_limb_trajectories(output, action_res["trails_to_draw"], action_cls, action_res["is_attack"])
        self._draw_spatial_relations(output, action_res["spatial_links"], action_res["aggression_arrows"])

        # Cálculo calibrado de Brusquedad (0..100%)
        if action_cls == "saludo":
            brusquedad_raw = min(32.0, action_probs.get("ataque", 0.0) * 100.0)
        else:
            vel_pct = min(100.0, (raw_vel / 2.15) * 100.0)
            acc_pct = min(100.0, (action_res["max_acceleration"] / max(1.0, THRESHOLDS.impact_linear_acc)) * 100.0)
            omega_pct = min(100.0, (action_res["max_angular_velocity"] / max(1.0, THRESHOLDS.strike_angular_vel_deg)) * 100.0)
            kin_pct = max(acc_pct, omega_pct)
            model_pct = action_probs.get("ataque", 0.0) * 100.0
            spike_pct = min(100.0, (motion_pct * 0.85) + (motion_spike * 2.1))

            if persons_count > 0 or hands_count > 0:
                brusquedad_raw = max(
                    model_pct,
                    0.50 * vel_pct + 0.30 * kin_pct + 0.20 * spike_pct,
                    spike_pct if (motion_pct >= 36.0 and motion_spike >= 14.0) else 0.0,
                )
                # Evitar falsos positivos en movimientos cotidianos lentos/suaves
                if (
                    action_cls == "normal"
                    and action_res["max_linear_vel"] < 2.2
                    and raw_vel < 1.35
                    and motion_spike < 14.0
                    and action_probs.get("ataque", 0.0) < 0.55
                ):
                    brusquedad_raw = min(brusquedad_raw, 46.0)
            else:
                brusquedad_raw = spike_pct if (motion_pct >= 34.0 and motion_spike >= 15.0) else min(42.0, motion_pct * 0.75)

        if now < self._warmup_until or now < self._silence_cooldown_until:
            brusquedad_raw = min(brusquedad_raw, 25.0)

        brusquedad_pct = min(100.0, max(brusquedad_raw, self.brusquedad_pct * 0.45))
        violence_score = brusquedad_pct

        # Disparo por 2-3 frames seguidos sobre el umbral calibrado (65%) o ataque temporal
        can_trigger = (
            now >= self._warmup_until
            and now >= self._silence_cooldown_until
            and action_cls != "saludo"
        )
        abrupt_hit = can_trigger and (
            brusquedad_raw >= float(self.brusquedad_threshold)
            or action_res["is_attack"]
        )
        if abrupt_hit:
            self._abrupt_streak = min(12, self._abrupt_streak + 1)
        else:
            self._abrupt_streak = max(0, self._abrupt_streak - 1)

        reason = ""
        triggered_now = can_trigger and (
            self._abrupt_streak >= 3
            or (self._abrupt_streak >= 2 and (brusquedad_raw >= 80.0 or action_res["is_attack"]))
        )
        if triggered_now:
            # Retención (Latch) de al menos 6 segundos para garantizar lectura en Web y Kivy
            self._threat_hold_until = max(self._threat_hold_until, now + 6.0)
            if action_res["attack_reason"]:
                reason = action_res["attack_reason"]
            elif raw_vel >= 1.45:
                reason = f"Golpe o movimiento violento (Brusquedad {int(round(brusquedad_pct))}% >= {self.brusquedad_threshold}%)"
            else:
                reason = f"Forcejeo o agitación brusca (Brusquedad {int(round(brusquedad_pct))}% >= {self.brusquedad_threshold}%)"

        threat_detected = now < self._threat_hold_until
        if threat_detected and not reason:
            reason = self.threat_reason or f"Agresión / movimiento violento (Brusquedad {int(round(brusquedad_pct))}%)"

        detected_parts = []
        if persons_count > 0:
            detected_parts.append(f"{persons_count} persona(s)")
        if hands_count > 0:
            detected_parts.append(f"{hands_count} mano(s)")
        if motion_found:
            detected_parts.append(f"mov {motion_pct:.0f}%")

        if threat_detected:
            summary = f"ALERTA: {reason}"
        elif action_cls == "saludo":
            summary = f"Saludo identificado ({action_conf * 100:.0f}%) · Brusquedad: {int(round(brusquedad_pct))}%"
        elif detected_parts:
            summary = f"Brusquedad: {int(round(brusquedad_pct))}% | Umbral: {self.brusquedad_threshold}% · " + ", ".join(detected_parts)
        else:
            summary = f"Brusquedad: {int(round(brusquedad_pct))}% | Umbral: {self.brusquedad_threshold}% · escena segura"

        with self._lock:
            self.persons_detected = persons_count
            self.hands_detected = hands_count
            self.motion_detected = motion_found
            self.motion_level = motion_pct
            self.landmark_velocity = velocity
            self.violence_score = violence_score
            self.brusquedad_pct = brusquedad_pct
            self.threat_detected = threat_detected
            self.threat_active = threat_detected
            self.threat_reason = reason if threat_detected else ""
            self.threat_summary = summary
            self.action_class = "ataque" if threat_detected else action_cls
            self.action_confidence = action_conf
            self.action_probs = action_probs
            self.max_linear_vel = action_res["max_linear_vel"]
            self.max_acceleration = action_res["max_acceleration"]
            self.max_jerk = action_res["max_jerk"]
            self.max_angular_velocity = action_res["max_angular_velocity"]
            self.max_angular_acc = action_res["max_angular_acc"]
            self.trajectory_straightness = action_res["trajectory_straightness"]
            self.horizontal_oscillations = action_res["horizontal_oscillations"]
            self.interperson_distance = action_res["interperson_distance"]
            self.aggression_vector_score = action_res["aggression_vector_score"]
            self.bbox_overlap = action_res["bbox_overlap"]
            cam_name = self.camera_name
            cam_id = self.camera_id

        # 4. Aviso rojo llamativo sobre el video cuando hay amenaza/violencia
        if threat_detected:
            self._draw_violence_alert_banner(output, reason)

        # 5. HUD inferior con medidor visual de Brusquedad, cinemática y clase temporal
        self._draw_live_hud(
            output,
            cam_name,
            persons_count,
            hands_count,
            motion_found,
            threat_detected,
            action_class="ataque" if threat_detected else action_cls,
            max_acc=action_res["max_acceleration"],
            max_omega=action_res["max_angular_velocity"],
            brusquedad_pct=int(round(brusquedad_pct)),
            brusquedad_threshold=int(self.brusquedad_threshold),
        )

        # 6. Registrar incidente en PostgreSQL con enfriamiento (8s)
        if threat_detected and self._on_detection_event is not None:
            if now - self._last_event_time >= self._event_cooldown_sec:
                self._last_event_time = now
                det_type = "persona_y_mano" if (persons_count > 0 and hands_count > 0) else (
                    "persona" if persons_count > 0 else ("mano" if hands_count > 0 else "movimiento")
                )
                try:
                    self._on_detection_event({
                        "detection_type": det_type,
                        "camera_id": cam_id,
                        "camera_name": cam_name,
                        "threat_status": "critical",
                        "details": {
                            "persons": persons_count,
                            "hands": hands_count,
                            "motion_level": round(motion_pct, 1),
                            "velocity": round(velocity, 2),
                            "acceleration": round(action_res["max_acceleration"], 2),
                            "jerk": round(action_res["max_jerk"], 1),
                            "angular_velocity_deg": round(action_res["max_angular_velocity"], 1),
                            "action_class": "ataque",
                            "action_confidence": round(action_conf, 3),
                            "interperson_distance": round(action_res["interperson_distance"], 2),
                            "aggression_vector_score": round(action_res["aggression_vector_score"], 2),
                            "violence_score": round(violence_score, 1),
                            "reason": reason,
                        },
                    })
                except Exception as exc:
                    print(f"[Vision] Error en callback de incidente: {exc}")

        return output

    # --------------------------------------------------------------- drawing
    def _draw_limb_trajectories(self, image, trails_to_draw, action_class: str, is_attack: bool):
        """Dibuja trayectorias de extremidades con grosor progresivo según contexto temporal."""
        if not trails_to_draw:
            return
        h, w = image.shape[:2]
        if is_attack or action_class == "ataque":
            color = (69, 28, 230)      # Rojo carmesí #E61C45 en BGR
        elif action_class == "saludo":
            color = (129, 185, 16)     # Verde esmeralda #10B981 en BGR
        else:
            color = (238, 211, 34)     # Cian #22D3EE en BGR

        for _, _, pts in trails_to_draw:
            n = len(pts)
            if n < 2:
                continue
            for i in range(1, n):
                p1 = (int(pts[i - 1][0] * w), int(pts[i - 1][1] * h))
                p2 = (int(pts[i][0] * w), int(pts[i][1] * h))
                thickness = 1 if i < n // 2 else (3 if is_attack else 2)
                cv2.line(image, p1, p2, color, thickness, cv2.LINE_AA)
            tip = (int(pts[-1][0] * w), int(pts[-1][1] * h))
            cv2.circle(image, tip, 4 if is_attack else 3, color, -1, cv2.LINE_AA)

    def _draw_spatial_relations(self, image, spatial_links, aggression_arrows):
        """Dibuja líneas de distancia entre personas y vectores dirigidos de agresión."""
        h, w = image.shape[:2]
        for c1, c2, dist, risk in spatial_links:
            p1 = (int(c1[0] * w), int(c1[1] * h))
            p2 = (int(c2[0] * w), int(c2[1] * h))
            if risk == "attack":
                col = (69, 28, 230)    # Rojo
            elif risk == "struggle":
                col = (89, 22, 225)    # Magenta/Rojo forcejeo
            elif risk == "close":
                col = (11, 158, 245)   # Ámbar
            else:
                col = (238, 211, 34)   # Cian seguro
            cv2.line(image, p1, p2, col, 2, cv2.LINE_AA)
            mid = ((p1[0] + p2[0]) // 2, (p1[1] + p2[1]) // 2)
            lbl = f"{dist:.1f}u ({risk.upper()})"
            self._draw_label(image, lbl, mid[0] - 32, max(24, mid[1] - 6), col)

        for origin, target, score in aggression_arrows:
            p1 = (int(origin[0] * w), int(origin[1] * h))
            p2 = (int(target[0] * w), int(target[1] * h))
            cv2.arrowedLine(image, p1, p2, (69, 28, 230), 3, cv2.LINE_AA, tipLength=0.22)

    def _draw_violence_alert_banner(self, image, reason: str):
        h, w = image.shape[:2]
        # Borde rojo de emergencia
        cv2.rectangle(image, (4, 4), (w - 5, h - 5), (69, 28, 230), 6)

        # Franja superior roja translúcida
        overlay = image.copy()
        cv2.rectangle(overlay, (0, 0), (w, 54), (45, 18, 215), -1)
        cv2.addWeighted(overlay, 0.82, image, 0.18, 0, image)

        banner = "! ALERTA DE AMENAZA: MOVIMIENTO BRUSCO / POSIBLE VIOLENCIA !"
        font = cv2.FONT_HERSHEY_SIMPLEX
        (tw, _), _ = cv2.getTextSize(banner, font, 0.62, 2)
        cv2.putText(
            image, banner, (max(14, (w - tw) // 2), 34),
            font, 0.62, (255, 255, 255), 2, cv2.LINE_AA
        )

    def _draw_landmarks_and_box(self, image, landmarks, connections,
                                box_color, joint_color, line_color,
                                label: str, padding: int = 12):
        h, w = image.shape[:2]
        points = []
        visible_xs = []
        visible_ys = []

        for lm in landmarks:
            px = int(lm.x * w)
            py = int(lm.y * h)
            vis = getattr(lm, "visibility", 1.0)
            points.append((px, py, vis))
            if vis is None or vis >= 0.35:
                if 0 <= px <= w and 0 <= py <= h:
                    visible_xs.append(px)
                    visible_ys.append(py)

        for start_idx, end_idx in connections:
            if start_idx < len(points) and end_idx < len(points):
                x1, y1, v1 = points[start_idx]
                x2, y2, v2 = points[end_idx]
                if (v1 is None or v1 >= 0.35) and (v2 is None or v2 >= 0.35):
                    cv2.line(image, (x1, y1), (x2, y2), line_color, 2, cv2.LINE_AA)

        for px, py, vis in points:
            if vis is None or vis >= 0.35:
                cv2.circle(image, (px, py), 4, joint_color, -1, cv2.LINE_AA)
                cv2.circle(image, (px, py), 5, (20, 20, 45), 1, cv2.LINE_AA)

        if visible_xs and visible_ys:
            x1 = max(2, min(visible_xs) - padding)
            y1 = max(2, min(visible_ys) - padding)
            x2 = min(w - 2, max(visible_xs) + padding)
            y2 = min(h - 2, max(visible_ys) + padding)
            cv2.rectangle(image, (x1, y1), (x2, y2), box_color, 2, cv2.LINE_AA)
            self._draw_label(image, label, x1, max(22, y1 - 6), box_color)

    @staticmethod
    def _draw_label(image, text: str, x: int, y: int, bg_color):
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.52
        thickness = 1
        (tw, th), _ = cv2.getTextSize(text, font, scale, thickness)
        x1 = max(0, x)
        y1 = max(0, y - th - 8)
        x2 = min(image.shape[1] - 1, x1 + tw + 12)
        y2 = min(image.shape[0] - 1, y + 4)
        cv2.rectangle(image, (x1, y1), (x2, y2), bg_color, -1)
        cv2.putText(
            image, text, (x1 + 6, y2 - 5),
            font, scale, (13, 21, 67), thickness + 1, cv2.LINE_AA
        )

    def _draw_live_hud(
        self,
        image,
        cam_name,
        persons,
        hands,
        motion,
        threat_detected,
        action_class: str = "normal",
        max_acc: float = 0.0,
        max_omega: float = 0.0,
        brusquedad_pct: int = 0,
        brusquedad_threshold: int = 65,
    ):
        h, w = image.shape[:2]
        overlay = image.copy()
        cv2.rectangle(overlay, (0, h - 46), (w, h), (67, 21, 13), -1)  # #0D1543 BGR
        cv2.addWeighted(overlay, 0.80, image, 0.20, 0, image)

        # Barra visual de Brusquedad en tiempo real sobre el borde del HUD
        bar_w = max(120, min(220, w // 4))
        bx1, by1 = 14, h - 40
        bx2, by2 = bx1 + bar_w, h - 32
        cv2.rectangle(image, (bx1, by1), (bx2, by2), (108, 42, 28), -1)
        fill_w = int(bar_w * max(0, min(100, brusquedad_pct)) / 100.0)
        bar_col = (69, 28, 230) if (threat_detected or brusquedad_pct >= brusquedad_threshold) else (
            (11, 158, 245) if brusquedad_pct >= int(brusquedad_threshold * 0.65) else (238, 211, 34)
        )
        if fill_w > 0:
            cv2.rectangle(image, (bx1, by1), (bx1 + fill_w, by2), bar_col, -1)
        tx = bx1 + int(bar_w * brusquedad_threshold / 100.0)
        cv2.line(image, (tx, by1 - 2), (tx, by2 + 2), (255, 255, 255), 2)

        ts = datetime.now().strftime("%H:%M:%S")
        hud_left = (
            f"Brusquedad: {brusquedad_pct}% | Umbral: {brusquedad_threshold}%  |  "
            f"P:{persons} M:{hands}  a:{max_acc:.1f} w:{max_omega:.0f}"
        )
        cv2.putText(
            image, hud_left, (14, h - 11),
            cv2.FONT_HERSHEY_SIMPLEX, 0.46, (255, 255, 255), 1, cv2.LINE_AA
        )
        if threat_detected:
            badge_text = "AMENAZA ACTIVA"
            badge_color = (69, 28, 230)
        elif action_class == "saludo":
            badge_text = f"SALUDO (SEGURO) · {ts}"
            badge_color = (129, 185, 16)
        else:
            badge_text = f"NORMAL · {ts}"
            badge_color = (238, 211, 34)
        (tw, _), _ = cv2.getTextSize(badge_text, cv2.FONT_HERSHEY_SIMPLEX, 0.48, 1)
        cv2.putText(
            image, badge_text, (w - tw - 14, h - 11),
            cv2.FONT_HERSHEY_SIMPLEX, 0.48, badge_color, 2, cv2.LINE_AA
        )

    def _draw_paused_hud(self, frame_bgr):
        output = frame_bgr.copy()
        h, w = output.shape[:2]
        overlay = output.copy()
        cv2.rectangle(overlay, (0, h - 38), (w, h), (67, 21, 13), -1)
        cv2.addWeighted(overlay, 0.78, output, 0.22, 0, output)
        ts = datetime.now().strftime("%H:%M:%S")
        cv2.putText(
            output, f"{self.camera_name}  |  Deteccion de amenazas en pausa  ·  {ts}",
            (14, h - 13), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 210, 240), 1, cv2.LINE_AA
        )
        return output

    @staticmethod
    def _build_status_frame(title: str, subtitle: str, accent=(238, 211, 34)):
        frame = np.zeros((540, 960, 3), dtype=np.uint8)
        frame[:] = (67, 21, 13)  # #0D1543 en BGR

        for x in range(0, 960, 48):
            cv2.line(frame, (x, 0), (x, 540), (88, 34, 22), 1)
        for y in range(0, 540, 48):
            cv2.line(frame, (0, y), (960, y), (88, 34, 22), 1)

        cv2.rectangle(frame, (150, 175), (810, 365), (108, 42, 28), -1)  # #1C2A6C en BGR
        cv2.rectangle(frame, (150, 175), (810, 365), accent, 2)

        font = cv2.FONT_HERSHEY_SIMPLEX
        (tw, _), _ = cv2.getTextSize(title, font, 0.95, 2)
        cv2.putText(
            frame, title, ((960 - tw) // 2, 255),
            font, 0.95, (255, 255, 255), 2, cv2.LINE_AA
        )

        (sw, _), _ = cv2.getTextSize(subtitle, font, 0.55, 1)
        cv2.putText(
            frame, subtitle, (max(165, (960 - sw) // 2), 305),
            font, 0.55, (220, 228, 248), 1, cv2.LINE_AA
        )
        return frame
