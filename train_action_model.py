"""
=============================================================================
ENTRENADOR DEL CLASIFICADOR TEMPORAL DE ACCIONES — SEGURIDAD SOS
=============================================================================
Entrena un modelo neuronal temporal (Conv1D temporal K=5 + Multi-Scale Pool +
MLP) sobre secuencias de T=16 fotogramas x F=14 características biomecánicas
y espaciales para distinguir:

    0 -> 'normal'  (reposo, caminar, estirarse, cruzar frente a otra persona)
    1 -> 'saludo'  (saludo lento, saludo enérgico, saludo con dos manos,
                    saludo cerca de otra persona)
    2 -> 'ataque'  (puñetazo recto, gancho/bofetada, empujón dirigido,
                    forcejeo cuerpo a cuerpo entre dos personas)

Las secuencias se generan simulando esqueletos articulados reales a 18–30 FPS
y extrayendo sus 14 características con las mismas ecuaciones exactas de
`action_analyzer.py` (PersonTrack + relación espacial multipersona), eliminando
desfases entre entrenamiento e inferencia en tiempo real.

Salida:
    models/action_sequence_model.npz
"""

import math
from pathlib import Path
import numpy as np

from action_analyzer import (
    ACTION_MODEL_PATH,
    CLASS_NAMES,
    LM_L_ANKLE,
    LM_L_ELBOW,
    LM_L_HIP,
    LM_L_KNEE,
    LM_L_SHOULDER,
    LM_L_WRIST,
    LM_NOSE,
    LM_R_ANKLE,
    LM_R_ELBOW,
    LM_R_HIP,
    LM_R_KNEE,
    LM_R_SHOULDER,
    LM_R_WRIST,
    NUM_FEATURES,
    SEQUENCE_LENGTH,
    BiomechanicalActionAnalyzer,
    PersonTrack,
    TemporalSequenceModel,
)


# ---------------------------------------------------------------------------
# Generador realista de poses 2D articuladas (simulación biomecánica temporal)
# ---------------------------------------------------------------------------

def _make_base_pose(cx: float, cy: float, scale: float, facing: float = 1.0) -> dict:
    """Construye una postura humana erguida normalizada centrada en (cx, cy)."""
    sw = scale * 0.50
    sh_y = cy - scale * 0.45
    hip_y = cy + scale * 0.48
    elbow_y = sh_y + scale * 0.42
    wrist_y = sh_y + scale * 0.80
    knee_y = hip_y + scale * 0.58
    ankle_y = hip_y + scale * 1.15

    return {
        LM_NOSE: (cx, sh_y - scale * 0.32),
        LM_L_SHOULDER: (cx - sw, sh_y),
        LM_R_SHOULDER: (cx + sw, sh_y),
        LM_L_ELBOW: (cx - sw * 1.12, elbow_y),
        LM_R_ELBOW: (cx + sw * 1.12, elbow_y),
        LM_L_WRIST: (cx - sw * 1.05, wrist_y),
        LM_R_WRIST: (cx + sw * 1.05, wrist_y),
        LM_L_HIP: (cx - sw * 0.72, hip_y),
        LM_R_HIP: (cx + sw * 0.72, hip_y),
        LM_L_KNEE: (cx - sw * 0.72, knee_y),
        LM_R_KNEE: (cx + sw * 0.72, knee_y),
        LM_L_ANKLE: (cx - sw * 0.72, ankle_y),
        LM_R_ANKLE: (cx + sw * 0.72, ankle_y),
    }


def _arm_ik_2d(shoulder, upper_len: float, lower_len: float, upper_ang: float, elbow_bend: float):
    """Cinemática directa de brazo: ángulo del hombro (rad) + flexión en codo."""
    ex = shoulder[0] + upper_len * math.cos(upper_ang)
    ey = shoulder[1] + upper_len * math.sin(upper_ang)
    lower_ang = upper_ang + elbow_bend
    wx = ex + lower_len * math.cos(lower_ang)
    wy = ey + lower_len * math.sin(lower_ang)
    return (ex, ey), (wx, wy)


def _add_jitter(pts: dict, rng: np.random.Generator, noise: float = 0.003) -> dict:
    return {
        k: (float(v[0] + rng.normal(0.0, noise)), float(v[1] + rng.normal(0.0, noise)))
        for k, v in pts.items()
    }


def _extract_sequence_from_frames(frames_poses: list[list[dict]], motion_levels: list[float], dt: float) -> np.ndarray:
    """Pasa una secuencia de poses por PersonTrack y análisis espacial exacto."""
    helper = BiomechanicalActionAnalyzer(model_path=Path("__nonexistent__.npz"))
    feats = []
    t = 10.0
    for pose_list, mot in zip(frames_poses, motion_levels):
        matched = helper._match_tracks(pose_list, t)
        active = []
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
        for tr, pts in matched:
            k = tr.update(pts, t)
            active.append(tr)
            for key in agg:
                agg[key] = max(agg[key], k[key])

        min_dist, max_overlap, max_vec_align, _, _ = helper._analyze_spatial_relations(active)
        feats.append(
            np.array(
                [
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
                    min(100.0, float(mot)),
                ],
                dtype=np.float32,
            )
        )
        t += dt

    return np.stack(feats[-SEQUENCE_LENGTH:], axis=0)  # (16, 14)


def _simulate_normal(rng: np.random.Generator) -> np.ndarray:
    """Simula acciones cotidianas (reposo, caminar, estirarse, abrazo calmo, 2 personas)."""
    sub = int(rng.integers(0, 7))
    n_frames = SEQUENCE_LENGTH + 4
    dt = float(rng.uniform(1.0 / 30.0, 1.0 / 18.0))
    scale = float(rng.uniform(0.14, 0.28))
    cx0 = float(rng.uniform(0.28, 0.72))
    cy0 = float(rng.uniform(0.38, 0.62))
    noise = float(rng.uniform(0.002, 0.006))

    frames = []
    motions = []
    upper_l = scale * 0.44
    lower_l = scale * 0.42
    dir_x = 1.0 if rng.random() > 0.5 else -1.0

    for f in range(n_frames):
        u = f / max(1, n_frames - 1)
        poses = []
        if sub == 0:
            # Reposo o leves micro-movimientos sentado/de pie
            p = _make_base_pose(cx0 + 0.006 * math.sin(u * 4.0), cy0, scale)
            mot = float(rng.uniform(0.0, 12.0))
            poses.append(_add_jitter(p, rng, noise))

        elif sub == 1:
            # Caminar normalmente con balanceo suave de brazos
            cx = cx0 + dir_x * scale * 0.75 * (u - 0.5)
            p = _make_base_pose(cx, cy0 + scale * 0.04 * math.sin(u * math.pi * 4.0), scale)
            swing = 0.25 * math.sin(u * math.pi * 3.0)
            p[LM_R_ELBOW], p[LM_R_WRIST] = _arm_ik_2d(
                p[LM_R_SHOULDER], upper_l, lower_l, math.pi * 0.5 + swing, -0.25
            )
            p[LM_L_ELBOW], p[LM_L_WRIST] = _arm_ik_2d(
                p[LM_L_SHOULDER], upper_l, lower_l, math.pi * 0.5 - swing, 0.25
            )
            mot = float(rng.uniform(8.0, 42.0))
            poses.append(_add_jitter(p, rng, noise))

        elif sub == 2:
            # Estirarse / levantar un objeto lentamente hacia arriba o al costado
            p = _make_base_pose(cx0, cy0, scale)
            ang = math.pi * 0.45 - 1.45 * (0.5 - 0.5 * math.cos(u * math.pi))
            p[LM_R_ELBOW], p[LM_R_WRIST] = _arm_ik_2d(
                p[LM_R_SHOULDER], upper_l, lower_l, ang, -0.35
            )
            mot = float(rng.uniform(6.0, 35.0))
            poses.append(_add_jitter(p, rng, noise))

        elif sub == 3:
            # Dos personas conversando tranquilamente o pasando a distancia segura
            sep = float(rng.uniform(1.35, 3.0)) * scale
            p1 = _make_base_pose(cx0 - sep * 0.5, cy0, scale)
            p2 = _make_base_pose(cx0 + sep * 0.5, cy0, scale)
            gest = 0.22 * math.sin(u * math.pi * 2.0)
            p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                p1[LM_R_SHOULDER], upper_l, lower_l, math.pi * 0.35 + gest, -0.8
            )
            mot = float(rng.uniform(8.0, 36.0))
            poses.append(_add_jitter(p1, rng, noise))
            poses.append(_add_jitter(p2, rng, noise))

        elif sub == 4:
            # Gesto cotidiano (rascarse la cabeza / acomodar el teléfono) sin impacto
            p = _make_base_pose(cx0, cy0, scale)
            prog = math.sin(u * math.pi)
            p[LM_R_ELBOW], p[LM_R_WRIST] = _arm_ik_2d(
                p[LM_R_SHOULDER], upper_l, lower_l, 0.85 - 0.9 * prog, -1.6 * prog - 0.2
            )
            mot = float(rng.uniform(10.0, 38.0))
            poses.append(_add_jitter(p, rng, noise))

        elif sub == 5:
            # Hard negative: persona levantándose o acercándose a cámara (alto motion_level, baja aceleración)
            sc_now = scale * (1.0 + 0.16 * u)
            p = _make_base_pose(cx0, cy0 - scale * 0.18 * u, sc_now)
            mot = float(rng.uniform(22.0, 58.0))
            poses.append(_add_jitter(p, rng, noise))

        else:
            # Hard negative: dos personas muy cerca / abrazo calmo (baja velocidad y aceleración)
            sep = float(rng.uniform(0.65, 1.15)) * scale
            p1 = _make_base_pose(cx0 - sep * 0.5, cy0, scale)
            p2 = _make_base_pose(cx0 + sep * 0.5, cy0, scale)
            sway = 0.08 * math.sin(u * math.pi * 2.0)
            p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                p1[LM_R_SHOULDER], upper_l, lower_l, 0.45 + sway, -0.9
            )
            mot = float(rng.uniform(8.0, 30.0))
            poses.append(_add_jitter(p1, rng, noise))
            poses.append(_add_jitter(p2, rng, noise))

        frames.append(poses)
        motions.append(mot)

    return _extract_sequence_from_frames(frames, motions, dt)


def _simulate_saludo(rng: np.random.Generator) -> np.ndarray:
    """Simula saludos variados incluyendo hard negatives (saludo enérgico cerca de cámara o con otra persona)."""
    sub = int(rng.integers(0, 6))
    n_frames = SEQUENCE_LENGTH + 4
    dt = float(rng.uniform(1.0 / 30.0, 1.0 / 18.0))
    scale = float(rng.uniform(0.15, 0.30))
    cx0 = float(rng.uniform(0.28, 0.72))
    cy0 = float(rng.uniform(0.42, 0.62))
    noise = float(rng.uniform(0.002, 0.0055))
    upper_l = scale * 0.44
    lower_l = scale * 0.43

    # Frecuencia de vaivén del saludo (1.6 a 3.8 ciclos -> 3 a 7 inversiones)
    cycles = float(rng.uniform(1.6, 3.8))
    amp = float(rng.uniform(0.25, 0.62)) if sub != 4 else float(rng.uniform(0.42, 0.72))
    phase0 = float(rng.uniform(0.0, math.pi * 2.0))
    side = 1 if rng.random() > 0.4 else -1

    frames = []
    motions = []
    has_other = sub in (3, 5)
    other_dist = float(rng.uniform(1.75, 3.2)) * scale if sub == 3 else float(rng.uniform(1.15, 1.85)) * scale

    for f in range(n_frames):
        u = f / max(1, n_frames - 1)
        p = _make_base_pose(cx0, cy0, scale)
        osc = amp * math.sin(phase0 + u * math.pi * 2.0 * cycles)

        if side == 1 or sub == 2:
            sh_ang = -math.pi * 0.28 + 0.14 * osc
            el_bend = -math.pi * 0.42 + osc
            p[LM_R_ELBOW], p[LM_R_WRIST] = _arm_ik_2d(
                p[LM_R_SHOULDER], upper_l, lower_l, sh_ang, el_bend
            )

        if side == -1 or sub == 2:
            sh_ang = -math.pi * 0.72 - 0.14 * osc
            el_bend = math.pi * 0.42 - osc
            p[LM_L_ELBOW], p[LM_L_WRIST] = _arm_ik_2d(
                p[LM_L_SHOULDER], upper_l, lower_l, sh_ang, el_bend
            )

        poses = [_add_jitter(p, rng, noise)]
        if has_other:
            p2 = _make_base_pose(min(0.88, cx0 + other_dist), cy0, scale)
            if sub == 5:
                # La segunda persona también saluda de vuelta
                osc2 = amp * 0.8 * math.sin(phase0 + 1.0 + u * math.pi * 2.0 * cycles)
                p2[LM_L_ELBOW], p2[LM_L_WRIST] = _arm_ik_2d(
                    p2[LM_L_SHOULDER], upper_l, lower_l, -math.pi * 0.72 - 0.12 * osc2, math.pi * 0.42 - osc2
                )
            poses.append(_add_jitter(p2, rng, noise))

        # Solapar explícitamente motion_level con ataque para que el modelo use cinemática/trayectoria
        if sub == 4:
            mot = float(rng.uniform(35.0, 68.0))
        elif sub == 1:
            mot = float(rng.uniform(18.0, 52.0))
        else:
            mot = float(rng.uniform(10.0, 42.0))
        frames.append(poses)
        motions.append(mot)

    return _extract_sequence_from_frames(frames, motions, dt)


def _simulate_ataque(rng: np.random.Generator) -> np.ndarray:
    """Simula agresiones: puñetazo balístico, gancho/bofetada, empujón dirigido, forcejeo."""
    sub = int(rng.integers(0, 4))
    n_frames = SEQUENCE_LENGTH + 4
    dt = float(rng.uniform(1.0 / 30.0, 1.0 / 20.0))
    scale = float(rng.uniform(0.15, 0.27))
    cx0 = float(rng.uniform(0.26, 0.56))
    cy0 = float(rng.uniform(0.42, 0.60))
    noise = float(rng.uniform(0.0015, 0.004))
    upper_l = scale * 0.45
    lower_l = scale * 0.45

    strike_start = int(rng.integers(5, 11))
    strike_dur = int(rng.integers(3, 6))
    dir_x = 1.0 if cx0 < 0.52 else -1.0

    frames = []
    motions = []

    for f in range(n_frames):
        poses = []
        if sub == 0:
            # Puñetazo recto balístico (aceleración súbita + extensión radial + frenado por impacto)
            p1 = _make_base_pose(cx0, cy0, scale)
            if f < strike_start:
                # Guardia recogida cerca del pecho
                sh_ang = 0.85 if dir_x > 0 else math.pi - 0.85
                el_bend = -1.85 if dir_x > 0 else 1.85
            elif f <= strike_start + strike_dur:
                k = (f - strike_start) / float(strike_dur)
                # Curva explosiva (alta aceleración y jerk al frenar en k=1)
                thrust = min(1.0, k ** 0.55)
                sh_ang = (0.85 * (1.0 - thrust) + (-0.05) * thrust) if dir_x > 0 else (
                    (math.pi - 0.85) * (1.0 - thrust) + (math.pi + 0.05) * thrust
                )
                el_bend = (-1.85 * (1.0 - thrust)) if dir_x > 0 else (1.85 * (1.0 - thrust))
                # Avance de hombro hacia el objetivo
                sh_pt = p1[LM_R_SHOULDER if dir_x > 0 else LM_L_SHOULDER]
                p1[LM_R_SHOULDER if dir_x > 0 else LM_L_SHOULDER] = (
                    sh_pt[0] + dir_x * scale * 0.35 * thrust,
                    sh_pt[1],
                )
            else:
                # Impacto / retracción rápida
                k_ret = min(1.0, (f - strike_start - strike_dur) / 4.0)
                sh_ang = (-0.05 + 0.7 * k_ret) if dir_x > 0 else (math.pi + 0.05 - 0.7 * k_ret)
                el_bend = (-1.4 * k_ret) if dir_x > 0 else (1.4 * k_ret)

            if dir_x > 0:
                p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                    p1[LM_R_SHOULDER], upper_l, lower_l, sh_ang, el_bend
                )
            else:
                p1[LM_L_ELBOW], p1[LM_L_WRIST] = _arm_ik_2d(
                    p1[LM_L_SHOULDER], upper_l, lower_l, sh_ang, el_bend
                )

            poses.append(_add_jitter(p1, rng, noise))
            if rng.random() > 0.25:
                # Víctima al alcance del golpe
                dist_v = float(rng.uniform(0.95, 1.55)) * scale
                p2 = _make_base_pose(cx0 + dir_x * dist_v, cy0, scale)
                poses.append(_add_jitter(p2, rng, noise))
            mot = float(rng.uniform(18.0, 82.0)) if strike_start <= f <= strike_start + strike_dur + 2 else float(rng.uniform(8.0, 28.0))

        elif sub == 1:
            # Gancho / bofetada de alta velocidad angular en hombro y codo
            p1 = _make_base_pose(cx0, cy0, scale)
            if f < strike_start:
                sh_ang = -1.65 if dir_x > 0 else -math.pi + 1.65
                el_bend = -0.75 if dir_x > 0 else 0.75
            elif f <= strike_start + strike_dur:
                k = (f - strike_start) / float(strike_dur)
                sh_ang = (-1.65 + 2.35 * k) if dir_x > 0 else (-math.pi + 1.65 - 2.35 * k)
                el_bend = (-0.75 + 0.45 * k) if dir_x > 0 else (0.75 - 0.45 * k)
            else:
                sh_ang = 0.70 if dir_x > 0 else -math.pi - 0.70
                el_bend = -0.30 if dir_x > 0 else 0.30

            if dir_x > 0:
                p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                    p1[LM_R_SHOULDER], upper_l, lower_l, sh_ang, el_bend
                )
            else:
                p1[LM_L_ELBOW], p1[LM_L_WRIST] = _arm_ik_2d(
                    p1[LM_L_SHOULDER], upper_l, lower_l, sh_ang, el_bend
                )
            poses.append(_add_jitter(p1, rng, noise))
            if rng.random() > 0.35:
                dist_v = float(rng.uniform(0.95, 1.60)) * scale
                p2 = _make_base_pose(cx0 + dir_x * dist_v, cy0, scale)
                poses.append(_add_jitter(p2, rng, noise))
            mot = float(rng.uniform(20.0, 88.0)) if strike_start <= f <= strike_start + strike_dur + 2 else float(rng.uniform(8.0, 30.0))

        elif sub == 2:
            # Empujón violento con ambas manos dirigido hacia otra persona
            dist_init = float(rng.uniform(1.05, 1.45)) * scale
            p1 = _make_base_pose(cx0, cy0, scale)
            p2_x = cx0 + dir_x * dist_init
            if f >= strike_start:
                k = min(1.0, (f - strike_start) / float(max(2, strike_dur)))
                p1 = _make_base_pose(cx0 + dir_x * scale * 0.42 * k, cy0, scale)
                sh_ang = -0.05 if dir_x > 0 else math.pi + 0.05
                el_bend = (-1.6 * (1.0 - k)) if dir_x > 0 else (1.6 * (1.0 - k))
                p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                    p1[LM_R_SHOULDER], upper_l, lower_l, sh_ang, el_bend
                )
                p1[LM_L_ELBOW], p1[LM_L_WRIST] = _arm_ik_2d(
                    p1[LM_L_SHOULDER], upper_l, lower_l, sh_ang, el_bend * 0.8
                )
                # Víctima retrocede por impacto
                if k > 0.65:
                    p2_x += dir_x * scale * 0.38 * (k - 0.65)
            p2 = _make_base_pose(p2_x, cy0, scale)
            poses.append(_add_jitter(p1, rng, noise))
            poses.append(_add_jitter(p2, rng, noise))
            mot = float(rng.uniform(42.0, 90.0)) if f >= strike_start else float(rng.uniform(12.0, 26.0))

        else:
            # Forcejeo cuerpo a cuerpo (dos personas solapadas, sacudidas rápidas sostenidas)
            sep = float(rng.uniform(0.42, 0.82)) * scale
            j1x = float(rng.uniform(-0.18, 0.18)) * scale
            j2x = float(rng.uniform(-0.18, 0.18)) * scale
            p1 = _make_base_pose(cx0 + j1x, cy0, scale)
            p2 = _make_base_pose(cx0 + sep + j2x, cy0, scale)
            ang1 = float(rng.uniform(-1.1, 0.8))
            ang2 = float(rng.uniform(2.2, 4.1))
            p1[LM_R_ELBOW], p1[LM_R_WRIST] = _arm_ik_2d(
                p1[LM_R_SHOULDER], upper_l, lower_l, ang1, float(rng.uniform(-1.4, 0.2))
            )
            p2[LM_L_ELBOW], p2[LM_L_WRIST] = _arm_ik_2d(
                p2[LM_L_SHOULDER], upper_l, lower_l, ang2, float(rng.uniform(-0.2, 1.4))
            )
            poses.append(_add_jitter(p1, rng, noise * 1.4))
            poses.append(_add_jitter(p2, rng, noise * 1.4))
            mot = float(rng.uniform(45.0, 95.0))

        frames.append(poses)
        motions.append(mot)

    return _extract_sequence_from_frames(frames, motions, dt)


def build_dataset(samples_per_class: int = 900, seed: int = 42):
    rng = np.random.default_rng(seed)
    X_list = []
    y_list = []

    print(f"[Train] Generando {samples_per_class * 3} secuencias biomecánicas (T={SEQUENCE_LENGTH}, F={NUM_FEATURES})...")
    for _ in range(samples_per_class):
        X_list.append(_simulate_normal(rng))
        y_list.append(0)
    for _ in range(samples_per_class):
        X_list.append(_simulate_saludo(rng))
        y_list.append(1)
    for _ in range(samples_per_class):
        X_list.append(_simulate_ataque(rng))
        y_list.append(2)

    X = np.stack(X_list, axis=0).astype(np.float32)  # (N, 16, 14)
    y = np.array(y_list, dtype=np.int64)

    perm = rng.permutation(len(y))
    return X[perm], y[perm]


# ---------------------------------------------------------------------------
# Entrenamiento Conv1D Temporal + Multi-Scale Pool + MLP (NumPy puro + Adam)
# ---------------------------------------------------------------------------

def train_temporal_model(
    samples_per_class: int = 900,
    epochs: int = 55,
    batch_size: int = 64,
    lr: float = 0.004,
    l2: float = 1e-4,
    seed: int = 42,
):
    X, y = build_dataset(samples_per_class=samples_per_class, seed=seed)
    N = len(y)
    split = int(N * 0.80)
    X_tr, y_tr = X[:split], y[:split]
    X_va, y_va = X[split:], y[split:]

    # Normalización por característica calculada solo con train
    feat_mean = X_tr.mean(axis=(0, 1)).astype(np.float32)
    feat_std = np.maximum(X_tr.std(axis=(0, 1)).astype(np.float32), 1e-4)

    X_tr_n = (X_tr - feat_mean) / feat_std
    X_va_n = (X_va - feat_mean) / feat_std

    rng = np.random.default_rng(seed + 100)
    K, F, C, H, num_classes = 5, NUM_FEATURES, 24, 32, len(CLASS_NAMES)
    pad = K // 2
    half = SEQUENCE_LENGTH // 2

    params = {
        "W_conv": (rng.normal(0, math.sqrt(2.0 / (K * F)), size=(K, F, C))).astype(np.float32),
        "b_conv": np.zeros(C, dtype=np.float32),
        "W1": (rng.normal(0, math.sqrt(2.0 / (3 * C)), size=(3 * C, H))).astype(np.float32),
        "b1": np.zeros(H, dtype=np.float32),
        "W2": (rng.normal(0, math.sqrt(2.0 / H), size=(H, num_classes))).astype(np.float32),
        "b2": np.zeros(num_classes, dtype=np.float32),
    }

    # Estado de Adam
    m = {k: np.zeros_like(v) for k, v in params.items()}
    v = {k: np.zeros_like(v) for k, v in params.items()}
    beta1, beta2, eps = 0.9, 0.999, 1e-8
    step = 0

    def forward_batch(Xb):
        B, T, _ = Xb.shape
        X_pad = np.pad(Xb, ((0, 0), (pad, pad), (0, 0)), mode="edge")
        z_conv = np.zeros((B, T, C), dtype=np.float32)
        for k_i in range(K):
            z_conv += np.einsum("btf,fc->btc", X_pad[:, k_i : k_i + T, :], params["W_conv"][k_i])
        z_conv += params["b_conv"]
        a_conv = np.maximum(0.0, z_conv)

        p_mean = a_conv.mean(axis=1)
        p_max = a_conv.max(axis=1)
        argmax_t = a_conv.argmax(axis=1)
        p_rec = a_conv[:, half:, :].mean(axis=1)
        pooled = np.concatenate([p_mean, p_max, p_rec], axis=1)

        z1 = pooled @ params["W1"] + params["b1"]
        h1 = np.maximum(0.0, z1)
        logits = h1 @ params["W2"] + params["b2"]
        logits_shift = logits - logits.max(axis=1, keepdims=True)
        exp_l = np.exp(logits_shift)
        probs = exp_l / exp_l.sum(axis=1, keepdims=True)
        cache = (X_pad, z_conv, a_conv, argmax_t, pooled, z1, h1, probs)
        return probs, cache

    best_val_acc = 0.0
    best_params = None

    print(f"[Train] Iniciando entrenamiento ({epochs} épocas, train={len(y_tr)}, val={len(y_va)})...")
    for epoch in range(1, epochs + 1):
        order = rng.permutation(len(y_tr))
        X_shuf = X_tr_n[order]
        y_shuf = y_tr[order]

        for start in range(0, len(y_tr), batch_size):
            Xb = X_shuf[start : start + batch_size]
            yb = y_shuf[start : start + batch_size]
            B = len(yb)

            probs, (X_pad, z_conv, a_conv, argmax_t, pooled, z1, h1, _) = forward_batch(Xb)
            T = Xb.shape[1]

            dlogits = probs.copy()
            dlogits[np.arange(B), yb] -= 1.0
            dlogits /= float(B)

            grads = {}
            grads["W2"] = h1.T @ dlogits + l2 * params["W2"]
            grads["b2"] = dlogits.sum(axis=0)

            dh1 = dlogits @ params["W2"].T
            dz1 = dh1 * (z1 > 0.0)
            grads["W1"] = pooled.T @ dz1 + l2 * params["W1"]
            grads["b1"] = dz1.sum(axis=0)

            dpooled = dz1 @ params["W1"].T
            dp_mean = dpooled[:, :C]
            dp_max = dpooled[:, C : 2 * C]
            dp_rec = dpooled[:, 2 * C :]

            da_conv = np.zeros((B, T, C), dtype=np.float32)
            da_conv += dp_mean[:, None, :] / float(T)
            da_conv[:, half:, :] += dp_rec[:, None, :] / float(T - half)
            b_idx = np.arange(B)[:, None]
            c_idx = np.arange(C)[None, :]
            da_conv[b_idx, argmax_t, c_idx] += dp_max

            dz_conv = da_conv * (z_conv > 0.0)
            grads["b_conv"] = dz_conv.sum(axis=(0, 1))
            dW_conv = np.zeros_like(params["W_conv"])
            for k_i in range(K):
                dW_conv[k_i] = (
                    np.einsum("btf,btc->fc", X_pad[:, k_i : k_i + T, :], dz_conv)
                    + l2 * params["W_conv"][k_i]
                )
            grads["W_conv"] = dW_conv

            step += 1
            lr_now = lr * (0.97 ** (epoch // 4))
            for name in params:
                m[name] = beta1 * m[name] + (1.0 - beta1) * grads[name]
                v[name] = beta2 * v[name] + (1.0 - beta2) * (grads[name] ** 2)
                m_hat = m[name] / (1.0 - beta1 ** step)
                v_hat = v[name] / (1.0 - beta2 ** step)
                params[name] -= lr_now * m_hat / (np.sqrt(v_hat) + eps)

        val_probs, _ = forward_batch(X_va_n)
        val_preds = val_probs.argmax(axis=1)
        val_acc = float((val_preds == y_va).mean())
        val_loss = float(-np.log(np.maximum(val_probs[np.arange(len(y_va)), y_va], 1e-7)).mean())

        if val_acc >= best_val_acc:
            best_val_acc = val_acc
            best_params = {k: val.copy() for k, val in params.items()}

        if epoch == 1 or epoch % 10 == 0 or epoch == epochs:
            print(f"  Época {epoch:02d}/{epochs} | val_loss={val_loss:.4f} | val_acc={val_acc * 100:.2f}%")

    # Evaluar matriz de confusión con los mejores pesos
    params = best_params
    val_probs, _ = forward_batch(X_va_n)
    val_preds = val_probs.argmax(axis=1)
    cm = np.zeros((num_classes, num_classes), dtype=np.int32)
    for t_lbl, p_lbl in zip(y_va, val_preds):
        cm[t_lbl, p_lbl] += 1

    print("\n[Train] Matriz de confusión (filas=real, columnas=predicción):")
    print("              " + "  ".join(f"{c:>8}" for c in CLASS_NAMES))
    for i, c_name in enumerate(CLASS_NAMES):
        row_str = "  ".join(f"{cm[i, j]:8d}" for j in range(num_classes))
        print(f"  {c_name:>10}  {row_str}")

    ACTION_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez(
        str(ACTION_MODEL_PATH),
        feat_mean=feat_mean,
        feat_std=feat_std,
        val_accuracy=np.float32(best_val_acc),
        W_conv=best_params["W_conv"],
        b_conv=best_params["b_conv"],
        W1=best_params["W1"],
        b1=best_params["b1"],
        W2=best_params["W2"],
        b2=best_params["b2"],
    )
    print(f"\n[Train] Modelo guardado en: {ACTION_MODEL_PATH} (val_acc={best_val_acc * 100:.2f}%)")

    # Verificación rápida de inferencia unitaria con TemporalSequenceModel
    loaded = TemporalSequenceModel(ACTION_MODEL_PATH)
    assert loaded.loaded, "Error cargando el modelo recién guardado"
    ok_single = 0
    for i in range(min(60, len(y_va))):
        cls_name, _, _ = loaded.predict(X_va[i])
        if cls_name == CLASS_NAMES[y_va[i]]:
            ok_single += 1
    print(f"[Train] Verificación TemporalSequenceModel.predict: {ok_single}/60 aciertos exactos.")
    return best_val_acc, cm


if __name__ == "__main__":
    train_temporal_model()
