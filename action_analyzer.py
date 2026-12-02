"""
=============================================================================
ANALIZADOR BIOMECÁNICO, TRAYECTORIAS Y CLASIFICADOR TEMPORAL — SEGURIDAD SOS
=============================================================================
1. Umbrales biomecánicos calibrados (invariantes a escala corporal):
   - Velocidad lineal de extremidad (unidades de torso/s)
   - Aceleración lineal súbita |dv/dt| (aislando impulsos de golpe/forcejeo)
   - Jerk |da/dt| (desaceleración brusca característica de impacto)
   - Velocidad angular articular |dθ/dt| en codo y hombro (°/s)
   - Aceleración angular |dω/dt| (°/s²)

2. Seguimiento de trayectoria de extremidades y mapeo espacial multipersona:
   - Seguimiento persistente de personas (centroid matching) y trayectorias
     de muñecas/tobillos en ventana deslizante.
   - Linealidad de trayectoria (straightness) y oscilaciones horizontales
     (saludo oscilatorio sobre el hombro vs trayectoria balística de golpe).
   - Mapeo espacial entre personas: distancia normalizada, solapamiento de
     cajas (forcejeo) y alineación vectorial coseno (vector extremidad -> torso/cabeza).

3. Clasificador temporal de secuencias de fotogramas (T = 16 frames x F = 14 features):
   - Modelo entrenado por train_action_model.py guardado en
     models/action_sequence_model.npz.
   - Clases: 'normal', 'saludo', 'ataque'.
"""

import math
from collections import deque
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

BASE_DIR = Path(__file__).resolve().parent
ACTION_MODEL_PATH = BASE_DIR / "models" / "action_sequence_model.npz"

SEQUENCE_LENGTH = 16
NUM_FEATURES = 14
CLASS_NAMES = ("normal", "saludo", "ataque")

# Índices MediaPipe Pose (33 landmarks)
LM_NOSE = 0
LM_L_SHOULDER = 11
LM_R_SHOULDER = 12
LM_L_ELBOW = 13
LM_R_ELBOW = 14
LM_L_WRIST = 15
LM_R_WRIST = 16
LM_L_HIP = 23
LM_R_HIP = 24
LM_L_KNEE = 25
LM_R_KNEE = 26
LM_L_ANKLE = 27
LM_R_ANKLE = 28


@dataclass(frozen=True)
class BiomechanicalThresholds:
    """Umbrales físicos que superan los límites de movimientos cotidianos."""

    # Movimientos cotidianos: caminar/saludar ~0.4–2.5 u_torso/s; golpe > 4.2 u_torso/s
    everyday_max_linear_vel: float = 2.8
    strike_linear_vel: float = 4.2

    # Aceleración súbita característica de impacto/puñetazo/empujón (u_torso/s²)
    everyday_max_linear_acc: float = 11.0
    impact_linear_acc: float = 18.0

    # Jerk |da/dt| (desaceleración brusca por impacto)
    impact_jerk: float = 65.0

    # Velocidad angular articular en codo/hombro (°/s):
    # Saludo/gestos cotidianos: 60–240 °/s | Golpe/bofetada/forcejeo: >= 340 °/s
    everyday_max_angular_vel_deg: float = 250.0
    strike_angular_vel_deg: float = 340.0

    # Aceleración angular súbita (°/s²)
    strike_angular_acc_deg: float = 1400.0

    # Linealidad de trayectoria (desplazamiento neto / longitud arco)
    wave_max_straightness: float = 0.48
    strike_min_straightness: float = 0.68

    # Proximidad espacial entre personas (en anchos de torso)
    personal_space_dist: float = 1.60
    struggle_contact_dist: float = 0.90

    # Alineación coseno vector extremidad -> objetivo (0..1)
    aggression_vector_cos: float = 0.68

    # Confianza mínima del clasificador temporal para confirmar ataque
    attack_prob_threshold: float = 0.78


THRESHOLDS = BiomechanicalThresholds()


def _joint_angle_deg(a, b, c) -> float | None:
    """Calcula el ángulo interior en el vértice B (en grados, 0..180)."""
    if a is None or b is None or c is None:
        return None
    v1x, v1y = a[0] - b[0], a[1] - b[1]
    v2x, v2y = c[0] - b[0], c[1] - b[1]
    n1 = math.hypot(v1x, v1y)
    n2 = math.hypot(v2x, v2y)
    if n1 < 1e-5 or n2 < 1e-5:
        return None
    cos_val = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (n1 * n2)))
    return math.degrees(math.acos(cos_val))


def _extract_pose_points(landmarks) -> dict:
    """Extrae diccionario de puntos normalizados visibles (x, y) de MediaPipe Pose."""
    pts = {}
    for idx in (
        LM_NOSE, LM_L_SHOULDER, LM_R_SHOULDER,
        LM_L_ELBOW, LM_R_ELBOW, LM_L_WRIST, LM_R_WRIST,
        LM_L_HIP, LM_R_HIP, LM_L_KNEE, LM_R_KNEE, LM_L_ANKLE, LM_R_ANKLE,
    ):
        if idx < len(landmarks):
            lm = landmarks[idx]
            vis = getattr(lm, "visibility", 1.0)
            if vis is None or vis >= 0.35:
                pts[idx] = (float(lm.x), float(lm.y))
    return pts


def _compute_torso_scale_and_center(pts: dict):
    """Calcula escala corporal (torso) y centro para normalizar cinemática."""
    ls, rs = pts.get(LM_L_SHOULDER), pts.get(LM_R_SHOULDER)
    lh, rh = pts.get(LM_L_HIP), pts.get(LM_R_HIP)

    shoulder_w = math.hypot(ls[0] - rs[0], ls[1] - rs[1]) if (ls and rs) else 0.0
    if ls and rs and lh and rh:
        s_mid = ((ls[0] + rs[0]) * 0.5, (ls[1] + rs[1]) * 0.5)
        h_mid = ((lh[0] + rh[0]) * 0.5, (lh[1] + rh[1]) * 0.5)
        torso_h = math.hypot(s_mid[0] - h_mid[0], s_mid[1] - h_mid[1])
        center = ((s_mid[0] + h_mid[0]) * 0.5, (s_mid[1] + h_mid[1]) * 0.5)
    elif ls and rs:
        s_mid = ((ls[0] + rs[0]) * 0.5, (ls[1] + rs[1]) * 0.5)
        torso_h = shoulder_w * 1.35
        center = s_mid
    else:
        xs = [p[0] for p in pts.values()]
        ys = [p[1] for p in pts.values()]
        if not xs:
            return 0.18, (0.5, 0.5), (0.0, 0.0, 0.0, 0.0)
        torso_h = max(0.12, max(ys) - min(ys)) * 0.55
        center = (sum(xs) / len(xs), sum(ys) / len(ys))

    scale = max(0.08, max(shoulder_w, torso_h * 0.72))

    xs = [p[0] for p in pts.values()]
    ys = [p[1] for p in pts.values()]
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)
    return scale, center, bbox


def _bbox_iou(b1, b2) -> float:
    x1 = max(b1[0], b2[0])
    y1 = max(b1[1], b2[1])
    x2 = min(b1[2], b2[2])
    y2 = min(b1[3], b2[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0.0:
        return 0.0
    a1 = max(1e-6, (b1[2] - b1[0]) * (b1[3] - b1[1]))
    a2 = max(1e-6, (b2[2] - b2[0]) * (b2[3] - b2[1]))
    return inter / (a1 + a2 - inter)


class TemporalSequenceModel:
    """Clasificador neuronal temporal en NumPy (1D Temporal Conv + Multi-Scale Pool + MLP).

    Recibe secuencias (T=16, F=14) y produce probabilidades calibradas sobre
    ['normal', 'saludo', 'ataque'] en < 0.5 ms en CPU.
    """

    def __init__(self, weights_path: Path = ACTION_MODEL_PATH):
        self.weights_path = Path(weights_path)
        self.loaded = False
        self.params = {}
        self.mean = np.zeros(NUM_FEATURES, dtype=np.float32)
        self.std = np.ones(NUM_FEATURES, dtype=np.float32)
        self.val_accuracy = 0.0
        self.load()

    def load(self) -> bool:
        if not self.weights_path.is_file():
            self.loaded = False
            return False
        try:
            data = np.load(str(self.weights_path), allow_pickle=False)
            self.mean = data["feat_mean"].astype(np.float32)
            self.std = np.maximum(data["feat_std"].astype(np.float32), 1e-5)
            self.val_accuracy = float(data["val_accuracy"]) if "val_accuracy" in data else 0.0
            self.params = {
                "W_conv": data["W_conv"].astype(np.float32),   # (K=5, F=14, C=24)
                "b_conv": data["b_conv"].astype(np.float32),   # (C=24,)
                "W1": data["W1"].astype(np.float32),           # (3*C=72, H=32)
                "b1": data["b1"].astype(np.float32),           # (H=32,)
                "W2": data["W2"].astype(np.float32),           # (H=32, 3)
                "b2": data["b2"].astype(np.float32),           # (3,)
            }
            self.loaded = True
            return True
        except Exception as exc:
            print(f"[ActionModel] No se pudo cargar {self.weights_path}: {exc}")
            self.loaded = False
            return False

    def predict(self, seq_tf: np.ndarray):
        """Predice (clase, confianza, dict_probs) para una secuencia (16, 14)."""
        if not self.loaded:
            return "normal", 0.0, {"normal": 1.0, "saludo": 0.0, "ataque": 0.0}

        x = (seq_tf.astype(np.float32) - self.mean) / self.std  # (T, F)
        W_conv = self.params["W_conv"]  # (K, F, C)
        b_conv = self.params["b_conv"]
        K, _, C = W_conv.shape
        T = x.shape[0]
        pad = K // 2
        x_pad = np.pad(x, ((pad, pad), (0, 0)), mode="edge")

        # 1D temporal convolution (valid over padded -> length T)
        conv_out = np.zeros((T, C), dtype=np.float32)
        for k in range(K):
            conv_out += x_pad[k : k + T] @ W_conv[k]
        conv_out = np.maximum(0.0, conv_out + b_conv)  # ReLU

        # Multi-scale temporal pooling: mean + max + recent-half mean (captura contexto temporal)
        half = T // 2
        pooled = np.concatenate(
            [conv_out.mean(axis=0), conv_out.max(axis=0), conv_out[half:].mean(axis=0)],
            axis=0,
        )  # (3*C,)

        h1 = np.maximum(0.0, pooled @ self.params["W1"] + self.params["b1"])
        logits = h1 @ self.params["W2"] + self.params["b2"]
        logits = logits - np.max(logits)
        exp_l = np.exp(logits)
        probs = exp_l / np.sum(exp_l)

        best_idx = int(np.argmax(probs))
        prob_map = {CLASS_NAMES[i]: round(float(probs[i]), 3) for i in range(len(CLASS_NAMES))}
        return CLASS_NAMES[best_idx], float(probs[best_idx]), prob_map


class PersonTrack:
    """Estado cinemático y trayectoria de extremidades de una persona rastreada."""

    def __init__(self, track_id: int, now: float):
        self.track_id = track_id
        self.last_seen = now
        self.scale = 0.2
        self.center = (0.5, 0.5)
        self.head = (0.5, 0.3)
        self.bbox = (0.0, 0.0, 0.0, 0.0)

        # Trayectorias recientes (x, y, t) por articulación clave
        self.trails = {
            LM_L_WRIST: deque(maxlen=20),
            LM_R_WRIST: deque(maxlen=20),
            LM_L_ANKLE: deque(maxlen=16),
            LM_R_ANKLE: deque(maxlen=16),
        }

        # Cinemática previa por extremidad: (pos, vel_vec, speed, acc, timestamp)
        self.prev_limb_state = {}
        # Ángulos articulares previos: {'l_elbow': (angle, omega, t), ...}
        self.prev_angles = {}

        # Vectores actuales de velocidad de extremidades para mapeo espacial
        self.active_limb_vectors = []  # [(origin_xy, vel_vec_xy, speed_norm)]

    def update(self, pts: dict, now: float) -> dict:
        self.last_seen = now
        self.scale, self.center, self.bbox = _compute_torso_scale_and_center(pts)
        self.head = pts.get(LM_NOSE, (self.center[0], self.center[1] - self.scale * 0.65))

        max_vel = 0.0
        max_acc = 0.0
        max_jerk = 0.0
        max_radial_ext = 0.0
        self.active_limb_vectors = []

        # 1. Cinemática lineal (velocidad, aceleración, jerk) y extensión radial de muñecas/tobillos
        limb_anchors = {
            LM_L_WRIST: pts.get(LM_L_SHOULDER, self.center),
            LM_R_WRIST: pts.get(LM_R_SHOULDER, self.center),
            LM_L_ANKLE: pts.get(LM_L_HIP, self.center),
            LM_R_ANKLE: pts.get(LM_R_HIP, self.center),
        }

        for lm_idx, anchor in limb_anchors.items():
            pos = pts.get(lm_idx)
            if pos is None:
                continue
            self.trails[lm_idx].append((pos[0], pos[1], now))

            prev = self.prev_limb_state.get(lm_idx)
            if prev is not None:
                p_pos, p_vvec, p_speed, p_acc, p_t, p_rad = prev
                dt = now - p_t
                if 0.015 <= dt <= 0.45:
                    vx = (pos[0] - p_pos[0]) / (dt * self.scale)
                    vy = (pos[1] - p_pos[1]) / (dt * self.scale)
                    speed = math.hypot(vx, vy)
                    ax = (vx - p_vvec[0]) / dt
                    ay = (vy - p_vvec[1]) / dt
                    acc = math.hypot(ax, ay)
                    jerk = abs(acc - p_acc) / dt

                    # Extensión radial desde el hombro/cadera (puñetazo/patada hacia afuera)
                    rad_now = math.hypot(pos[0] - anchor[0], pos[1] - anchor[1]) / self.scale
                    rad_vel = max(0.0, (rad_now - p_rad) / dt)

                    max_vel = max(max_vel, speed)
                    max_acc = max(max_acc, acc)
                    max_jerk = max(max_jerk, jerk)
                    max_radial_ext = max(max_radial_ext, rad_vel)

                    if speed >= 1.2:
                        self.active_limb_vectors.append((pos, (vx, vy), speed))

                    self.prev_limb_state[lm_idx] = (pos, (vx, vy), speed, acc, now, rad_now)
                else:
                    rad_now = math.hypot(pos[0] - anchor[0], pos[1] - anchor[1]) / self.scale
                    self.prev_limb_state[lm_idx] = (pos, (0.0, 0.0), 0.0, 0.0, now, rad_now)
            else:
                rad_now = math.hypot(pos[0] - anchor[0], pos[1] - anchor[1]) / self.scale
                self.prev_limb_state[lm_idx] = (pos, (0.0, 0.0), 0.0, 0.0, now, rad_now)

        # 2. Velocidad y aceleración angular en codos y hombros (°/s y °/s²)
        angle_defs = {
            "l_elbow": (pts.get(LM_L_SHOULDER), pts.get(LM_L_ELBOW), pts.get(LM_L_WRIST)),
            "r_elbow": (pts.get(LM_R_SHOULDER), pts.get(LM_R_ELBOW), pts.get(LM_R_WRIST)),
            "l_shoulder": (pts.get(LM_L_HIP), pts.get(LM_L_SHOULDER), pts.get(LM_L_ELBOW)),
            "r_shoulder": (pts.get(LM_R_HIP), pts.get(LM_R_SHOULDER), pts.get(LM_R_ELBOW)),
        }
        max_elbow_omega = 0.0
        max_shoulder_omega = 0.0
        max_ang_acc = 0.0

        for name, (a, b, c) in angle_defs.items():
            ang = _joint_angle_deg(a, b, c)
            if ang is None:
                continue
            prev_a = self.prev_angles.get(name)
            if prev_a is not None:
                p_ang, p_omega, p_t = prev_a
                dt = now - p_t
                if 0.015 <= dt <= 0.45:
                    omega = abs(ang - p_ang) / dt
                    ang_acc = abs(omega - p_omega) / dt
                    if "elbow" in name:
                        max_elbow_omega = max(max_elbow_omega, omega)
                    else:
                        max_shoulder_omega = max(max_shoulder_omega, omega)
                    max_ang_acc = max(max_ang_acc, ang_acc)
                    self.prev_angles[name] = (ang, omega, now)
                else:
                    self.prev_angles[name] = (ang, 0.0, now)
            else:
                self.prev_angles[name] = (ang, 0.0, now)

        # 3. Análisis de trayectoria de muñecas (saludo oscilatorio vs ataque lineal)
        wrist_above = 0.0
        ls, rs = pts.get(LM_L_SHOULDER), pts.get(LM_R_SHOULDER)
        for w_idx, s_pt in ((LM_L_WRIST, ls), (LM_R_WRIST, rs)):
            w_pt = pts.get(w_idx)
            if w_pt and s_pt:
                # En coordenadas de imagen Y crece hacia abajo; positivo = muñeca encima del hombro
                rel_h = (s_pt[1] - w_pt[1]) / self.scale
                wrist_above = max(wrist_above, max(-1.0, min(1.5, rel_h)))

        best_straightness = 0.0
        max_oscillations = 0.0
        for w_idx in (LM_L_WRIST, LM_R_WRIST):
            trail = list(self.trails[w_idx])
            if len(trail) >= 5:
                recent = trail[-12:]
                net_dx = recent[-1][0] - recent[0][0]
                net_dy = recent[-1][1] - recent[0][1]
                net_disp = math.hypot(net_dx, net_dy)
                arc_len = sum(
                    math.hypot(recent[i][0] - recent[i - 1][0], recent[i][1] - recent[i - 1][1])
                    for i in range(1, len(recent))
                )
                if arc_len > 0.04 * self.scale:
                    straight = min(1.0, net_disp / arc_len)
                    best_straightness = max(best_straightness, straight)

                # Contar inversiones de dirección en eje X (característico de saludo)
                dxs = [
                    recent[i][0] - recent[i - 1][0]
                    for i in range(1, len(recent))
                    if abs(recent[i][0] - recent[i - 1][0]) > 0.012 * self.scale
                ]
                sign_changes = 0
                for i in range(1, len(dxs)):
                    if dxs[i] * dxs[i - 1] < 0:
                        sign_changes += 1
                max_oscillations = max(max_oscillations, float(sign_changes))

        return {
            "max_vel": min(15.0, max_vel),
            "max_acc": min(80.0, max_acc),
            "max_jerk": min(300.0, max_jerk),
            "max_elbow_omega": min(1200.0, max_elbow_omega),
            "max_shoulder_omega": min(1200.0, max_shoulder_omega),
            "max_ang_acc": min(6000.0, max_ang_acc),
            "wrist_above": wrist_above,
            "straightness": best_straightness,
            "oscillations": max_oscillations,
            "radial_ext": min(12.0, max_radial_ext),
        }


class BiomechanicalActionAnalyzer:
    """Orquestador de seguimiento multipersona, mapeo espacial e inferencia temporal."""

    def __init__(self, model_path: Path = ACTION_MODEL_PATH):
        self.model = TemporalSequenceModel(model_path)
        self.tracks: dict[int, PersonTrack] = {}
        self._next_track_id = 1
        self._seq_buffer = deque(maxlen=SEQUENCE_LENGTH)
        self._attack_streak = 0
        self.last_result = {
            "action_class": "normal",
            "action_confidence": 1.0,
            "action_probs": {"normal": 1.0, "saludo": 0.0, "ataque": 0.0},
            "max_linear_vel": 0.0,
            "max_acceleration": 0.0,
            "max_jerk": 0.0,
            "max_angular_velocity": 0.0,
            "max_angular_acc": 0.0,
            "trajectory_straightness": 0.0,
            "horizontal_oscillations": 0.0,
            "interperson_distance": 5.0,
            "aggression_vector_score": 0.0,
            "bbox_overlap": 0.0,
            "is_attack": False,
            "attack_reason": "",
            "trails_to_draw": [],
            "spatial_links": [],
            "aggression_arrows": [],
            "model_loaded": self.model.loaded,
            "model_val_accuracy": round(self.model.val_accuracy * 100.0, 1),
        }

    def reset(self):
        self.tracks.clear()
        self._seq_buffer.clear()
        self._attack_streak = 0

    def _match_tracks(self, pose_dicts: list[dict], now: float) -> list[tuple[PersonTrack, dict]]:
        """Empareja poses detectadas con tracks existentes por proximidad de centroide."""
        # Limpiar tracks antiguos (> 1.2s sin verse)
        stale = [tid for tid, tr in self.tracks.items() if now - tr.last_seen > 1.2]
        for tid in stale:
            del self.tracks[tid]

        matched = []
        used_tids = set()

        for pts in pose_dicts:
            _, center, _ = _compute_torso_scale_and_center(pts)
            best_tid = None
            best_dist = 0.25
            for tid, tr in self.tracks.items():
                if tid in used_tids:
                    continue
                d = math.hypot(center[0] - tr.center[0], center[1] - tr.center[1])
                if d < best_dist:
                    best_dist = d
                    best_tid = tid

            if best_tid is None:
                tr = PersonTrack(self._next_track_id, now)
                self._next_track_id += 1
                self.tracks[tr.track_id] = tr
            else:
                tr = self.tracks[best_tid]

            used_tids.add(tr.track_id)
            matched.append((tr, pts))

        return matched

    def _analyze_spatial_relations(self, active_tracks: list[PersonTrack]):
        """Mapea relación espacial entre personas y vectores dirigidos de agresión."""
        min_dist = 5.0
        max_overlap = 0.0
        max_vec_align = 0.0
        spatial_links = []
        aggression_arrows = []

        n = len(active_tracks)
        for i in range(n):
            for j in range(i + 1, n):
                a, b = active_tracks[i], active_tracks[j]
                avg_scale = max(0.08, (a.scale + b.scale) * 0.5)
                dist = math.hypot(a.center[0] - b.center[0], a.center[1] - b.center[1]) / avg_scale
                overlap = _bbox_iou(a.bbox, b.bbox)
                min_dist = min(min_dist, dist)
                max_overlap = max(max_overlap, overlap)

                pair_risk = "safe"
                if dist < THRESHOLDS.struggle_contact_dist or overlap > 0.22:
                    pair_risk = "struggle"
                elif dist < THRESHOLDS.personal_space_dist:
                    pair_risk = "close"

                # Evaluar vectores de extremidades de A hacia B y de B hacia A
                for attacker, target in ((a, b), (b, a)):
                    for origin, (vx, vy), speed in attacker.active_limb_vectors:
                        v_norm = math.hypot(vx, vy)
                        if v_norm < 1e-4:
                            continue
                        # Evaluar hacia torso y cabeza del objetivo
                        for tgt_pt in (target.center, target.head):
                            tx = tgt_pt[0] - origin[0]
                            ty = tgt_pt[1] - origin[1]
                            t_dist = math.hypot(tx, ty)
                            if t_dist < 1e-4:
                                continue
                            cos_sim = (vx * tx + vy * ty) / (v_norm * t_dist)
                            if cos_sim > 0.0 and dist < 2.6:
                                score = cos_sim * min(1.0, speed / THRESHOLDS.strike_linear_vel)
                                if score > max_vec_align:
                                    max_vec_align = score
                                if cos_sim >= THRESHOLDS.aggression_vector_cos and speed >= 2.8:
                                    pair_risk = "attack"
                                    aggression_arrows.append((origin, tgt_pt, score))

                spatial_links.append((a.center, b.center, dist, pair_risk))

        return min_dist, max_overlap, max_vec_align, spatial_links, aggression_arrows

    def analyze_frame(self, pose_landmarks_list, motion_level: float, now: float) -> dict:
        """Procesa un frame, actualiza el búfer temporal (16 frames) y clasifica la acción."""
        pose_dicts = [_extract_pose_points(lms) for lms in (pose_landmarks_list or [])]
        pose_dicts = [d for d in pose_dicts if len(d) >= 3]

        matched = self._match_tracks(pose_dicts, now)
        active_tracks = []

        agg = {
            "max_vel": 0.0,
            "max_acc": 0.0,
            "max_jerk": 0.0,
            "max_elbow_omega": 0.0,
            "max_shoulder_omega": 0.0,
            "max_ang_acc": 0.0,
            "wrist_above": 0.0,
            "straightness": 0.0,
            "oscillations": 0.0,
            "radial_ext": 0.0,
        }

        trails_to_draw = []
        for tr, pts in matched:
            k = tr.update(pts, now)
            active_tracks.append(tr)
            for key in agg:
                agg[key] = max(agg[key], k[key])

            for lm_idx in (LM_L_WRIST, LM_R_WRIST):
                pts_trail = [(p[0], p[1]) for p in tr.trails[lm_idx]]
                if len(pts_trail) >= 2:
                    trails_to_draw.append((tr.track_id, lm_idx, pts_trail))

        min_dist, max_overlap, max_vec_align, spatial_links, aggression_arrows = (
            self._analyze_spatial_relations(active_tracks)
        )

        # Vector de 14 características biomecánicas y espaciales del fotograma actual
        feat_vec = np.array([
            agg["max_vel"],
            agg["max_acc"],
            agg["max_jerk"],
            agg["max_elbow_omega"],
            agg["max_shoulder_omega"],
            agg["max_ang_acc"],
            agg["wrist_above"],
            agg["straightness"],
            agg["oscillations"],
            agg["radial_ext"],
            min(5.0, min_dist),
            max_vec_align,
            max_overlap,
            min(100.0, float(motion_level)),
        ], dtype=np.float32)

        self._seq_buffer.append(feat_vec)

        # Inferencia sobre la secuencia temporal de 16 fotogramas
        if len(self._seq_buffer) >= SEQUENCE_LENGTH and self.model.loaded:
            seq_arr = np.stack(list(self._seq_buffer), axis=0)  # (16, 14)
            action_cls, confidence, probs = self.model.predict(seq_arr)
        elif len(self._seq_buffer) >= 4 and self.model.loaded:
            # Rellenar inicio con el primer frame para respuesta temprana suave
            buf_list = list(self._seq_buffer)
            pad_n = SEQUENCE_LENGTH - len(buf_list)
            seq_arr = np.stack(([buf_list[0]] * pad_n) + buf_list, axis=0)
            action_cls, confidence, probs = self.model.predict(seq_arr)
        else:
            action_cls, confidence = "normal", 1.0
            probs = {"normal": 1.0, "saludo": 0.0, "ataque": 0.0}

        max_ang_vel = max(agg["max_elbow_omega"], agg["max_shoulder_omega"])

        # Compuerta biomecánica de seguridad anti falsos positivos:
        # Un saludo oscilatorio sobre el hombro nunca dispara alerta de ataque.
        biomech_impact = (
            agg["max_acc"] >= THRESHOLDS.impact_linear_acc
            or max_ang_vel >= THRESHOLDS.strike_angular_vel_deg
            or agg["max_ang_acc"] >= THRESHOLDS.strike_angular_acc_deg
            or (max_vec_align >= THRESHOLDS.aggression_vector_cos and agg["max_vel"] >= THRESHOLDS.strike_linear_vel)
            or (max_overlap >= 0.28 and agg["max_vel"] >= 2.6)
        )

        is_wave_signature = (
            action_cls == "saludo"
            or (
                agg["wrist_above"] >= 0.20
                and agg["oscillations"] >= 2.0
                and agg["straightness"] <= THRESHOLDS.wave_max_straightness
                and max_vec_align < 0.45
            )
        )

        attack_frame_ok = (
            action_cls == "ataque"
            and probs.get("ataque", 0.0) >= THRESHOLDS.attack_prob_threshold
            and biomech_impact
            and not is_wave_signature
        )

        if attack_frame_ok:
            self._attack_streak = min(12, self._attack_streak + 1)
        else:
            self._attack_streak = max(0, self._attack_streak - 2)

        is_attack = self._attack_streak >= 3
        attack_reason = ""
        if is_attack:
            if aggression_arrows:
                attack_reason = (
                    f"Ataque dirigido detectado (a={agg['max_acc']:.1f}, "
                    f"w={max_ang_vel:.0f} deg/s, vec={max_vec_align:.2f})"
                )
            elif max_overlap >= 0.22:
                attack_reason = (
                    f"Forcejeo entre personas (dist={min_dist:.2f}, a={agg['max_acc']:.1f})"
                )
            else:
                attack_reason = (
                    f"Impacto/golpe brusco (a={agg['max_acc']:.1f} u/s², "
                    f"w={max_ang_vel:.0f} deg/s)"
                )

        result = {
            "action_class": "saludo" if is_wave_signature and not is_attack else action_cls,
            "action_confidence": round(confidence, 3),
            "action_probs": probs,
            "max_linear_vel": round(agg["max_vel"], 2),
            "max_acceleration": round(agg["max_acc"], 2),
            "max_jerk": round(agg["max_jerk"], 1),
            "max_angular_velocity": round(max_ang_vel, 1),
            "max_angular_acc": round(agg["max_ang_acc"], 1),
            "trajectory_straightness": round(agg["straightness"], 2),
            "horizontal_oscillations": int(agg["oscillations"]),
            "interperson_distance": round(min_dist, 2),
            "aggression_vector_score": round(max_vec_align, 2),
            "bbox_overlap": round(max_overlap, 2),
            "is_attack": is_attack,
            "attack_reason": attack_reason,
            "trails_to_draw": trails_to_draw,
            "spatial_links": spatial_links,
            "aggression_arrows": aggression_arrows,
            "model_loaded": self.model.loaded,
            "model_val_accuracy": round(self.model.val_accuracy * 100.0, 1),
            "thresholds": asdict(THRESHOLDS),
        }
        self.last_result = result
        return result
