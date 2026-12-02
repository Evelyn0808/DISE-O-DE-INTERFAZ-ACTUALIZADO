/* ==========================================================================
   SEGURIDAD SOS — CONTROLADOR WEB COMPLETO (16 VISTAS + 7 DIÁLOGOS + IA + GRITOS)
   ========================================================================== */

const SosApp = {
    user: {
        id: 0,
        name: '',
        phone: '',
        postal: '170150',
    },
    isLoggedIn: false,
    currentScreen: 'home',
    camFilter: 'all',
    cameras: [],
    previewCamera: null,
    termsData: null,

    // Visión e IA
    cameraEnabled: true,
    cameraConnected: false,
    threatDetectionEnabled: true,
    threatDetected: false,

    // Sirena Web Audio API (respeta switches Sonido de alarma / Modo silencioso)
    sirenCtx: null,
    sirenOsc: null,
    sirenGain: null,
    sirenSweepTimer: null,
    sirenPlaying: false,
    sirenSilenced: false,
    screamAlertActive: false,
    screamSustainedStart: 0,
    screamHoldUntil: 0,

    // Micrófono
    micActive: false,
    micStream: null,
    micCtx: null,
    micAnalyser: null,
    micRafId: null,

    // GPS + Leaflet OpenStreetMap
    gpsActive: false,
    gpsWatchId: null,
    coords: { lat: null, lng: null },
    address: 'Ubicación en espera — presiona Activar',
    map: null,
    mapMarker: null,
    mapCircle: null,
    lastGeocodeAt: 0,

    // Permisos y preferencias (07 · Ajustes)
    permStep: 1,
    permissions: { camera: false, microphone: false, location: false },
    prefs: { notifications: true, alarmSound: true, silentMode: false },
};

const SCREEN_TITLES = {
    home: 'Inicio / SOS',
    sos: 'Alerta SOS',
    cameras: 'Mis cámaras y Monitoreo IA',
    profile: 'Mi perfil',
    contacts: 'Contactos de emergencia',
    settings: 'Ajustes',
    terms: 'Términos y condiciones',
    permissions: 'Permisos del dispositivo (Pasos 1–3)',
};

document.addEventListener('DOMContentLoaded', () => {
    setupAudioUnlock();
    syncAuthVisibility();
    initMap();
    bindEvents();
    setupSosHold('btn-home-sos', 'home-sos-ring', 'home-sos-status');
    setupSosHold('btn-ded-sos', 'ded-sos-ring', 'ded-sos-status');
    setupOtpInputs();
    renderPermissionWizard();
    restoreRememberedSession();

    setInterval(() => { if (SosApp.isLoggedIn) pollDetectionStatus(); }, 900);
    setInterval(() => { if (SosApp.isLoggedIn) pollAlerts(); }, 4500);
    setInterval(() => { if (SosApp.isLoggedIn) pollServerStatus(); }, 5000);
});

async function restoreRememberedSession() {
    try {
        const remember = localStorage.getItem('seguridad_sos_remember') === 'true';
        const saved = JSON.parse(localStorage.getItem('seguridad_sos_user') || 'null');
        if (!remember || !saved || !saved.id || Number(saved.id) <= 0) {
            localStorage.removeItem('seguridad_sos_user');
            localStorage.setItem('seguridad_sos_remember', 'false');
            SosApp.isLoggedIn = false;
            syncAuthVisibility();
            return;
        }
        const resp = await fetch(`/api/user/${encodeURIComponent(saved.id)}`);
        if (!resp.ok) {
            localStorage.removeItem('seguridad_sos_user');
            localStorage.setItem('seguridad_sos_remember', 'false');
            SosApp.isLoggedIn = false;
            syncAuthVisibility();
            return;
        }
        const data = await resp.json();
        if (data.success && data.user && Number(data.user.id) > 0) {
            enterApp({ ...data.user, postal: saved.postal || '170150' }, true);
        } else {
            localStorage.removeItem('seguridad_sos_user');
            localStorage.setItem('seguridad_sos_remember', 'false');
            SosApp.isLoggedIn = false;
            syncAuthVisibility();
        }
    } catch {
        SosApp.isLoggedIn = false;
        syncAuthVisibility();
    }
}

/* ==========================================================================
   DESBLOQUEO DE AUDIO + SIRENA WEB AUDIO API + DETECTOR DE GRITOS (>82% x 0.8s)
   ========================================================================== */
function setupAudioUnlock() {
    const unlock = () => {
        try {
            if (!SosApp.sirenCtx) {
                const Ctx = window.AudioContext || window.webkitAudioContext;
                if (Ctx) SosApp.sirenCtx = new Ctx();
            }
            if (SosApp.sirenCtx?.state === 'suspended') {
                SosApp.sirenCtx.resume().catch(() => {});
            }
        } catch {}
    };
    window.addEventListener('pointerdown', unlock, { passive: true });
    window.addEventListener('keydown', unlock, { passive: true });
}

function triggerAlarmBannerAndSound(reason) {
    document.getElementById('alarm-reason-text').textContent = reason;
    document.getElementById('alarm-banner').classList.remove('hidden');

    // Respetar switches de Ajustes (Sonido de alarma & Modo silencioso)
    if (!SosApp.prefs.alarmSound || SosApp.prefs.silentMode || SosApp.sirenSilenced) {
        return;
    }
    if (SosApp.sirenPlaying) return;

    try {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return;
        if (!SosApp.sirenCtx) SosApp.sirenCtx = new Ctx();
        if (SosApp.sirenCtx.state === 'suspended') SosApp.sirenCtx.resume().catch(() => {});

        const osc = SosApp.sirenCtx.createOscillator();
        const gain = SosApp.sirenCtx.createGain();
        osc.type = 'sawtooth';
        osc.frequency.setValueAtTime(720, SosApp.sirenCtx.currentTime);
        gain.gain.setValueAtTime(0.18, SosApp.sirenCtx.currentTime);
        osc.connect(gain);
        gain.connect(SosApp.sirenCtx.destination);
        osc.start();

        SosApp.sirenOsc = osc;
        SosApp.sirenGain = gain;
        SosApp.sirenPlaying = true;

        let high = true;
        clearInterval(SosApp.sirenSweepTimer);
        SosApp.sirenSweepTimer = setInterval(() => {
            if (!SosApp.sirenOsc || !SosApp.sirenCtx) return;
            const now = SosApp.sirenCtx.currentTime;
            SosApp.sirenOsc.frequency.cancelScheduledValues(now);
            SosApp.sirenOsc.frequency.linearRampToValueAtTime(high ? 1360 : 720, now + 0.35);
            high = !high;
        }, 380);
    } catch {}
}

function stopSiren(manualSilence = false) {
    if (manualSilence) {
        SosApp.sirenSilenced = true;
        SosApp.screamAlertActive = false;
        SosApp.screamHoldUntil = 0;
        SosApp.threatDetected = false;
        fetch('/api/detection/silence', { method: 'POST' }).catch(() => {});
    }
    clearInterval(SosApp.sirenSweepTimer);
    SosApp.sirenSweepTimer = null;
    if (SosApp.sirenOsc) {
        try { SosApp.sirenOsc.stop(); SosApp.sirenOsc.disconnect(); } catch {}
        SosApp.sirenOsc = null;
    }
    if (SosApp.sirenGain) {
        try { SosApp.sirenGain.disconnect(); } catch {}
        SosApp.sirenGain = null;
    }
    SosApp.sirenPlaying = false;
    if (manualSilence || (!SosApp.threatDetected && !SosApp.screamAlertActive)) {
        document.getElementById('alarm-banner').classList.add('hidden');
    }
    if (manualSilence) showToast('Alarma silenciada.');
}

/* ==========================================================================
   VINCULACIÓN DE EVENTOS
   ========================================================================== */
function bindEvents() {
    document.getElementById('btn-silence-alarm').addEventListener('click', () => stopSiren(true));

    // Auth 01 / 02 / 08
    document.getElementById('tab-login').addEventListener('click', () => setAuthMode('login'));
    document.getElementById('tab-register').addEventListener('click', () => setAuthMode('register'));
    document.getElementById('link-forgot-pin').addEventListener('click', () => setAuthMode('recover'));
    document.getElementById('btn-back-login').addEventListener('click', () => setAuthMode('login'));
    document.getElementById('link-reg-terms').addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        openTermsViewerModal();
    });
    document.getElementById('btn-terms-modal-accept').addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        const chk = document.getElementById('reg-terms-check');
        if (chk) chk.checked = true;
        closeModal('modal-terms-viewer');
        showToast('Términos y Condiciones aceptados.');
    });
    document.getElementById('form-login').addEventListener('submit', handleLogin);
    document.getElementById('form-register').addEventListener('submit', handleRegister);
    document.getElementById('form-recover').addEventListener('submit', handleRecoverPin);
    document.getElementById('btn-send-code').addEventListener('click', () => {
        const inputs = document.querySelectorAll('#otp-circles .otp-input');
        '123456'.split('').forEach((d, i) => { if (inputs[i]) inputs[i].value = d; });
        showToast('Código de 6 dígitos enviado.');
    });

    // Sidebar (11)
    document.querySelectorAll('.nav-btn[data-screen]').forEach(btn => {
        btn.addEventListener('click', () => {
            navigateScreen(btn.dataset.screen);
            document.getElementById('sidebar').classList.remove('open');
        });
    });
    document.querySelectorAll('[data-goto]').forEach(btn => {
        btn.addEventListener('click', () => navigateScreen(btn.dataset.goto));
    });
    document.getElementById('btn-mobile-drawer').addEventListener('click', () => {
        document.getElementById('sidebar').classList.toggle('open');
    });

    // Modales 12 & 13
    document.getElementById('btn-open-logout-modal').addEventListener('click', () => openModal('modal-logout'));
    document.getElementById('btn-confirm-logout').addEventListener('click', confirmLogout);
    document.getElementById('btn-review-terms-modal').addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        closeModal('modal-terms-required');
        openTermsViewerModal();
    });

    // 03 Inicio & 09 SOS
    document.getElementById('btn-call-911').addEventListener('click', () => showToast('Llamando al 911 — Emergencias...'));
    document.getElementById('btn-share-loc').addEventListener('click', () => {
        toggleLiveLocation(true);
        openModal('modal-saved');
    });
    document.getElementById('btn-sos-instant').addEventListener('click', triggerSosAlert);

    // 04 Cámaras + IA + GPS
    document.getElementById('btn-cam-power').addEventListener('click', toggleCameraPower);
    document.getElementById('btn-mic-power').addEventListener('click', toggleMicrophone);
    document.getElementById('btn-ai-toggle').addEventListener('click', toggleThreatDetection);
    document.getElementById('btn-gps-toggle').addEventListener('click', () => toggleLiveLocation());
    document.getElementById('live-cam-select').addEventListener('change', () => {
        const isCustom = document.getElementById('live-cam-select').value === 'custom_url';
        document.getElementById('live-rtsp-row').classList.toggle('hidden', !isCustom);
    });
    document.getElementById('btn-live-cam-switch').addEventListener('click', applyLiveCameraSwitch);
    document.querySelectorAll('.filter-pill[data-cam-filter]').forEach(btn => {
        btn.addEventListener('click', () => {
            SosApp.camFilter = btn.dataset.camFilter;
            document.querySelectorAll('.filter-pill').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            renderCamerasGrid();
        });
    });
    document.getElementById('btn-open-add-cam').addEventListener('click', () => openModal('modal-add-camera'));
    document.getElementById('form-modal-add-camera').addEventListener('submit', handleModalAddCamera);
    document.getElementById('btn-preview-play').addEventListener('click', handlePreviewPlay);

    // 05 Perfil & 06 Contactos & 07 Ajustes
    document.getElementById('btn-open-edit-profile').addEventListener('click', openEditProfileDialog);
    document.getElementById('form-modal-edit-profile').addEventListener('submit', handleEditProfile);
    document.getElementById('btn-open-change-pin').addEventListener('click', () => openModal('modal-change-pin'));
    document.getElementById('btn-settings-pin').addEventListener('click', () => openModal('modal-change-pin'));
    document.getElementById('form-modal-change-pin').addEventListener('submit', handleChangePin);
    document.getElementById('btn-open-add-contact').addEventListener('click', () => openModal('modal-add-contact'));
    document.getElementById('form-modal-add-contact').addEventListener('submit', handleModalAddContact);
    document.getElementById('btn-open-privacy-from-profile').addEventListener('click', openPrivacyDialog);
    document.getElementById('btn-settings-privacy').addEventListener('click', openPrivacyDialog);
    document.getElementById('btn-help-center').addEventListener('click', () => showToast('Centro de ayuda SEGURIDAD SOS: soporte@vigia.local'));

    document.getElementById('btn-priv-share-loc').addEventListener('click', () => {
        toggleLiveLocation(true);
        SosApp.permissions.location = true;
        renderPrivacyStates();
        closeModal('modal-privacy');
        openModal('modal-saved');
    });
    document.getElementById('btn-priv-allowed').addEventListener('click', () => {
        SosApp.permissions = { camera: true, microphone: true, location: true };
        renderPrivacyStates();
        closeModal('modal-privacy');
        openModal('modal-saved');
    });

    ['sw-notifications', 'sw-alarm-sound', 'sw-silent-mode'].forEach(id => {
        document.getElementById(id).addEventListener('change', () => {
            SosApp.prefs.notifications = document.getElementById('sw-notifications').checked;
            SosApp.prefs.alarmSound = document.getElementById('sw-alarm-sound').checked;
            SosApp.prefs.silentMode = document.getElementById('sw-silent-mode').checked;
            if (!SosApp.prefs.alarmSound || SosApp.prefs.silentMode) stopSiren(false);
            showToast('Preferencia actualizada.');
        });
    });

    // 10 Términos & 14-16 Permisos
    document.getElementById('btn-accept-terms').addEventListener('click', handleAcceptTerms);
    document.getElementById('btn-perm-allow').addEventListener('click', handlePermAllow);
    document.getElementById('btn-perm-skip').addEventListener('click', advancePermStep);

    document.querySelectorAll('[data-close-modal]').forEach(btn => {
        btn.addEventListener('click', () => closeModal(btn.dataset.closeModal));
    });
}

/* ==========================================================================
   NAVEGACIÓN Y AUTH (01, 02, 08, 12, 13)
   ========================================================================== */
function syncAuthVisibility() {
    document.getElementById('auth-wrapper').classList.toggle('hidden', SosApp.isLoggedIn);
    document.getElementById('app-shell').classList.toggle('hidden', !SosApp.isLoggedIn);
}

function setAuthMode(mode) {
    document.getElementById('auth-tabs').classList.toggle('hidden', mode === 'recover');
    document.getElementById('tab-login').classList.toggle('active', mode === 'login');
    document.getElementById('tab-register').classList.toggle('active', mode === 'register');
    document.getElementById('form-login').classList.toggle('hidden', mode !== 'login');
    document.getElementById('form-register').classList.toggle('hidden', mode !== 'register');
    document.getElementById('form-recover').classList.toggle('hidden', mode !== 'recover');
}

function navigateScreen(screenName) {
    SosApp.currentScreen = screenName;
    document.querySelectorAll('.nav-btn[data-screen]').forEach(b => b.classList.toggle('active', b.dataset.screen === screenName));
    document.querySelectorAll('.screen-view').forEach(v => v.classList.toggle('active', v.id === `screen-${screenName}`));
    document.getElementById('screen-heading').textContent = SCREEN_TITLES[screenName] || 'SEGURIDAD SOS';

    if (screenName === 'cameras') {
        loadCameras();
        if (SosApp.map) setTimeout(() => SosApp.map.invalidateSize(), 120);
    }
    if (screenName === 'contacts' || screenName === 'home') loadContacts();
    if (screenName === 'terms') loadTerms();
    if (screenName === 'sos') pollAlerts();
}

function enterApp(userObj, remember = false) {
    if (!userObj || !userObj.id || Number(userObj.id) <= 0) {
        showToast('Debes iniciar sesión con una cuenta válida.');
        return;
    }
    SosApp.user = {
        id: Number(userObj.id),
        name: userObj.name || '',
        phone: userObj.phone || '',
        postal: userObj.postal || '170150',
    };
    SosApp.isLoggedIn = true;
    if (remember) {
        localStorage.setItem('seguridad_sos_user', JSON.stringify(SosApp.user));
        localStorage.setItem('seguridad_sos_remember', 'true');
    } else {
        localStorage.removeItem('seguridad_sos_user');
        localStorage.setItem('seguridad_sos_remember', 'false');
    }
    syncAuthVisibility();
    renderUserData();
    navigateScreen('home');
    refreshAllData();
}

function renderUserData() {
    const fullName = (SosApp.user.name || '').trim();
    const first = fullName ? fullName.split(' ')[0] : 'Usuario';
    document.getElementById('home-greeting').textContent = `Hola, ${first} 👋`;
    document.getElementById('profile-name-val').textContent = fullName || '--';
    document.getElementById('profile-phone-val').textContent = SosApp.user.phone || '--';
    document.getElementById('profile-postal-val').textContent = SosApp.user.postal || '170150';
}

async function handleLogin(e) {
    e.preventDefault();
    const phone = document.getElementById('login-phone').value.trim();
    const pin = document.getElementById('login-pin').value.trim();
    const remember = document.getElementById('login-remember').checked;
    const resp = await fetch('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, pin }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
        showToast(data.message || 'Credenciales incorrectas.');
        return;
    }
    enterApp(data.user, remember);
    showToast(data.message || 'Sesión iniciada.');
}

async function handleRegister(e) {
    e.preventDefault();
    if (!document.getElementById('reg-terms-check').checked) {
        openModal('modal-terms-required');
        return;
    }
    const name = document.getElementById('reg-name').value.trim();
    const phone = document.getElementById('reg-phone').value.trim();
    const postal = document.getElementById('reg-postal').value.trim() || '170150';
    const pin = document.getElementById('reg-pin').value.trim();
    const remember = document.getElementById('reg-remember').checked;

    const resp = await fetch('/api/register', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, phone, pin }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) {
        showToast(data.message || 'No se pudo crear la cuenta.');
        return;
    }
    enterApp({ ...data.user, postal }, remember);
    SosApp.permStep = 1;
    renderPermissionWizard();
    navigateScreen('permissions');
}

async function handleRecoverPin(e) {
    e.preventDefault();
    const phone = document.getElementById('rec-phone').value.trim();
    const newPin = document.getElementById('rec-new-pin').value.trim();
    await fetch('/api/recover/pin', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ phone, new_pin: newPin }),
    }).catch(() => {});
    setAuthMode('login');
    openModal('modal-saved');
}

function setupOtpInputs() {
    const inputs = Array.from(document.querySelectorAll('#otp-circles .otp-input'));
    inputs.forEach((inp, idx) => {
        inp.addEventListener('input', () => {
            inp.value = inp.value.replace(/\D/g, '').slice(0, 1);
            if (inp.value && inputs[idx + 1]) inputs[idx + 1].focus();
        });
    });
}

async function confirmLogout() {
    closeModal('modal-logout');
    await fetch('/api/logout', { method: 'POST' }).catch(() => {});
    SosApp.isLoggedIn = false;
    SosApp.user = { id: 0, name: '', phone: '', postal: '170150' };
    localStorage.removeItem('seguridad_sos_user');
    localStorage.setItem('seguridad_sos_remember', 'false');
    setAuthMode('login');
    syncAuthVisibility();
    showToast('Sesión cerrada.');
}

/* ==========================================================================
   BOTÓN SOS (MANTENER 3 SEGUNDOS -> PostgreSQL incidents + overlay SOS Enviado)
   ========================================================================== */
function setupSosHold(btnId, ringId, statusId) {
    const btn = document.getElementById(btnId);
    const ring = document.getElementById(ringId);
    const statusEl = document.getElementById(statusId);
    if (!btn || !ring) return;

    const circ = 502.65;
    let rafId = null;
    let startTs = 0;

    const reset = () => {
        cancelAnimationFrame(rafId);
        btn.classList.remove('holding');
        ring.style.strokeDashoffset = circ;
        if (statusEl) statusEl.textContent = 'Mantén pulsado 3 segundos';
    };

    const start = (e) => {
        e.preventDefault();
        btn.classList.add('holding');
        startTs = performance.now();
        const tick = (now) => {
            const elapsed = now - startTs;
            const prog = Math.min(elapsed / 3000, 1);
            ring.style.strokeDashoffset = circ * (1 - prog);
            const secLeft = Math.max(1, Math.ceil((3000 - elapsed) / 1000));
            if (statusEl) statusEl.textContent = `Enviando alerta en ${secLeft}s...`;
            if (prog < 1) rafId = requestAnimationFrame(tick);
            else {
                reset();
                triggerSosAlert();
            }
        };
        cancelAnimationFrame(rafId);
        rafId = requestAnimationFrame(tick);
    };

    btn.addEventListener('mousedown', start);
    btn.addEventListener('mouseup', reset);
    btn.addEventListener('mouseleave', reset);
    btn.addEventListener('touchstart', start, { passive: false });
    btn.addEventListener('touchend', reset);
    btn.addEventListener('touchcancel', reset);
}

async function triggerSosAlert() {
    SosApp.sirenSilenced = false;
    triggerAlarmBannerAndSound('ALERTA SOS ACTIVADA');
    try {
        const resp = await fetch('/api/sos', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                user_id: SosApp.user.id || null,
                source: 'web_seguridad_sos',
                location_text: SosApp.gpsActive ? SosApp.address : 'Ubicación local',
                latitude: SosApp.coords.lat,
                longitude: SosApp.coords.lng,
            }),
        });
        const data = await resp.json();
        document.getElementById('modal-sos-sent-msg').textContent =
            data.message || 'Alerta SOS registrada en incidents y notificada a tus contactos.';
        openModal('modal-sos-sent');
        pollAlerts();
    } catch {
        showToast('Error al enviar alerta SOS.');
    }
}

/* ==========================================================================
   IA, CÁMARAS, ALERTAS, CONTACTOS, PERFIL, TÉRMINOS Y PERMISOS
   ========================================================================== */
async function refreshAllData() {
    await Promise.allSettled([
        pollServerStatus(),
        pollDetectionStatus(),
        loadCameras(),
        loadContacts(),
        pollAlerts(),
        loadTerms(),
    ]);
}

async function pollServerStatus() {
    try {
        const resp = await fetch('/api/status');
        if (!resp.ok) return;
        const data = await resp.json();
        document.getElementById('db-status-text').textContent = data.database_connected
            ? 'Monitor local · PGSQL'
            : 'Monitor local';
    } catch {}
}

async function pollDetectionStatus() {
    try {
        const resp = await fetch('/api/detection/status');
        if (!resp.ok) return;
        syncVisionUI(await resp.json());
    } catch {}
}

function syncVisionUI(st) {
    SosApp.cameraEnabled = Boolean(st.camera_enabled);
    SosApp.cameraConnected = Boolean(st.camera_connected);
    SosApp.threatDetectionEnabled = Boolean(st.threat_detection_enabled);
    SosApp.threatDetected = Boolean(st.threat_detected);
    if (st.camera_connected) SosApp.permissions.camera = true;

    document.getElementById('live-cam-title').textContent = st.camera_name || 'Cámara integrada (0)';
    document.getElementById('live-fps-chip').textContent = `${Math.round(st.fps || 0)} FPS`;
    document.querySelector('#cnt-persons strong').textContent = st.persons_detected ?? 0;
    document.querySelector('#cnt-hands strong').textContent = st.hands_detected ?? 0;
    document.querySelector('#cnt-motion strong').textContent = st.motion_detected ? 'SÍ' : 'NO';

    const actionEl = document.querySelector('#cnt-action strong');
    if (actionEl) {
        const cls = String(st.action_class || 'normal').toUpperCase();
        actionEl.textContent = cls;
        actionEl.style.color = cls === 'ATAQUE' ? '#E61C45' : (cls === 'SALUDO' ? '#10B981' : '#22D3EE');
    }
    const kinEl = document.getElementById('cnt-kinematics');
    if (kinEl) {
        const acc = Number(st.max_acceleration || 0).toFixed(1);
        const omega = Math.round(Number(st.max_angular_velocity || 0));
        const distPart = (st.persons_detected >= 2 && Number(st.interperson_distance) < 4.9)
            ? ` · d: <strong>${Number(st.interperson_distance).toFixed(1)}u</strong>`
            : '';
        kinEl.innerHTML = `a: <strong>${acc}</strong> · ω: <strong>${omega}°/s</strong>${distPart}`;
    }

    // Medidor visual en vivo: Brusquedad: XX% | Umbral: 65%
    const brPct = Math.max(0, Math.min(100, Math.round(Number(st.brusquedad_pct ?? st.violence_score ?? 0))));
    const brThresh = Math.round(Number(st.brusquedad_threshold ?? 65));
    const clsName = String(st.action_class || 'normal').toUpperCase();
    ['home', 'cam'].forEach(prefix => {
        const txt = document.getElementById(`${prefix}-brusquedad-txt`);
        const fill = document.getElementById(`${prefix}-brusquedad-fill`);
        const pill = document.getElementById(`${prefix}-action-pill`);
        if (txt) txt.textContent = `Brusquedad: ${brPct}% | Umbral: ${brThresh}%`;
        if (fill) {
            fill.style.width = `${brPct}%`;
            fill.classList.toggle('crit', brPct >= brThresh || Boolean(st.threat_detected));
            fill.classList.toggle('warn', brPct >= Math.round(brThresh * 0.65) && brPct < brThresh && !st.threat_detected);
        }
        if (pill) {
            pill.textContent = clsName;
            pill.style.color = clsName === 'ATAQUE' ? '#E61C45' : (clsName === 'SALUDO' ? '#10B981' : '#22D3EE');
        }
    });

    const badge = document.getElementById('live-badge');
    const badgeTxt = document.getElementById('live-badge-text');
    if (!SosApp.cameraEnabled) {
        badge.classList.add('is-off');
        badgeTxt.textContent = 'CÁMARA APAGADA';
    } else if (!SosApp.cameraConnected) {
        badge.classList.add('is-off');
        badgeTxt.textContent = 'CONECTANDO...';
    } else {
        badge.classList.remove('is-off');
        badgeTxt.textContent = 'EN VIVO';
    }

    const btnCam = document.getElementById('btn-cam-power');
    btnCam.classList.toggle('is-off', !SosApp.cameraEnabled);
    document.getElementById('ico-cam-power').textContent = SosApp.cameraEnabled ? 'videocam_off' : 'videocam';
    document.getElementById('lbl-cam-power').textContent = SosApp.cameraEnabled ? 'Apagar cámara' : 'Encender cámara';

    document.getElementById('ai-status-title').textContent = st.status_text || 'Detección de manos y personas activa';
    document.getElementById('ai-status-sub').textContent = st.threat_summary || 'Calibrado anti falsos positivos';
    document.getElementById('btn-ai-toggle').textContent = SosApp.threatDetectionEnabled
        ? 'Detener amenazas'
        : 'Activar amenazas';
    document.getElementById('btn-ai-toggle').classList.toggle('is-off', !SosApp.threatDetectionEnabled);

    const isAlarmCondition = (SosApp.threatDetectionEnabled && SosApp.threatDetected) || (Date.now() < SosApp.screamHoldUntil);
    document.getElementById('video-stage').classList.toggle('threat', isAlarmCondition);
    document.getElementById('threat-bar').classList.toggle('is-threat', isAlarmCondition);

    if (isAlarmCondition) {
        const reason = SosApp.screamAlertActive
            ? '¡GRITO / VOZ MUY FUERTE SOSTENIDA DETECTADA!'
            : (st.threat_reason || 'Movimientos violentos sostenidos detectados');
        triggerAlarmBannerAndSound(reason);
    } else {
        SosApp.sirenSilenced = false;
        SosApp.screamAlertActive = false;
        if (SosApp.sirenPlaying) stopSiren(false);
        else document.getElementById('alarm-banner').classList.add('hidden');
    }

    // Sensores CAM (top + circular)
    const camState = !SosApp.cameraEnabled ? 'off' : (SosApp.cameraConnected ? 'on' : 'idle');
    const camTxt = !SosApp.cameraEnabled ? 'APAGADA' : (SosApp.cameraConnected ? 'ACTIVA' : 'CONECTANDO');
    updateSensor('cam', camState, camTxt);
}

async function toggleCameraPower() {
    const resp = await fetch('/api/camera/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !SosApp.cameraEnabled }),
    });
    const data = await resp.json();
    if (data.status) syncVisionUI(data.status);
}

async function toggleThreatDetection() {
    const next = !SosApp.threatDetectionEnabled;
    if (!next) stopSiren(false);
    const resp = await fetch('/api/detection/toggle', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: next }),
    });
    const data = await resp.json();
    if (data.status) syncVisionUI(data.status);
}

async function applyLiveCameraSwitch() {
    const sel = document.getElementById('live-cam-select');
    let source = sel.value;
    let cameraType = sel.options[sel.selectedIndex]?.dataset?.type || 'externa';
    let name = sel.options[sel.selectedIndex]?.textContent || '';
    if (source === 'custom_url') {
        source = document.getElementById('live-rtsp-url').value.trim();
        if (!source) { showToast('Ingresa la URL RTSP o HTTP.'); return; }
        name = 'Cámara externa IP';
        cameraType = 'externa';
    }
    const resp = await fetch('/api/cameras/switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, name, camera_type: cameraType, save: true }),
    });
    const data = await resp.json();
    if (data.status) syncVisionUI(data.status);
    loadCameras();
    showToast(data.message || 'Cámara aplicada.');
}

async function loadCameras() {
    try {
        const resp = await fetch('/api/cameras');
        if (!resp.ok) return;
        const data = await resp.json();
        SosApp.cameras = data.cameras || [];
        renderCamerasGrid();
        const sel = document.getElementById('live-cam-select');
        const activeSrc = data.active ? String(data.active.camera_source) : '0';
        const existing = new Set(Array.from(sel.options).map(o => o.value));
        SosApp.cameras.forEach(c => {
            const s = String(c.source ?? '0');
            if (!existing.has(s)) {
                const opt = document.createElement('option');
                opt.value = s;
                opt.dataset.type = c.camera_type || 'externa';
                opt.textContent = c.name;
                sel.insertBefore(opt, sel.querySelector('option[value="custom_url"]'));
                existing.add(s);
            }
        });
        if (existing.has(activeSrc)) sel.value = activeSrc;
    } catch {}
}

function renderCamerasGrid() {
    const cams = SosApp.cameras;
    const onCount = cams.filter(c => c.status === 'connected').length;
    document.getElementById('cameras-subtitle').textContent = `${cams.length} cámaras en PostgreSQL · OpenCV + MediaPipe`;
    document.getElementById('filter-all').textContent = `Todas (${cams.length})`;
    document.getElementById('filter-online').textContent = `En línea (${onCount})`;
    document.getElementById('filter-offline').textContent = `Sin conexión (${cams.length - onCount})`;

    const filtered = cams.filter(c =>
        SosApp.camFilter === 'all'
        || (SosApp.camFilter === 'online' && c.status === 'connected')
        || (SosApp.camFilter === 'offline' && c.status !== 'connected')
    );

    const grid = document.getElementById('cameras-cards-grid');
    grid.innerHTML = filtered.length ? filtered.map(c => {
        const isOn = c.status === 'connected';
        const n = escapeHtml(c.name);
        const s = escapeHtml(c.source);
        return `
            <article class="cam-card-item">
                <div class="cam-thumb">
                    <img src="/api/snapshot?t=${Date.now()}" alt="${n}">
                    <span class="cam-status-badge ${isOn ? 'online' : 'offline'}">
                        <span class="cyan-dot"></span> ${isOn ? 'En línea' : 'Sin conexión'}
                    </span>
                </div>
                <div class="cam-card-body">
                    <div class="fw-700">${n}</div>
                    <div class="text-muted-sm">${escapeHtml(c.zone_name || 'Local')} · ${s}</div>
                    <button class="btn-pink-sm mt-8" type="button" onclick="openCameraPreview('${n.replace(/'/g, "\\'")}', '${s.replace(/'/g, "\\'")}', '${escapeHtml(c.camera_type || 'externa')}')">
                        Reproducir
                    </button>
                </div>
            </article>
        `;
    }).join('') : '<div class="sos-card subtitle">Sin cámaras en este filtro.</div>';
}

function openCameraPreview(name, source, cameraType) {
    SosApp.previewCamera = { name, source, cameraType };
    document.getElementById('preview-cam-title').textContent = name;
    document.getElementById('preview-cam-img').src = `/api/snapshot?t=${Date.now()}`;
    openModal('modal-cam-preview');
}
window.openCameraPreview = openCameraPreview;

async function handlePreviewPlay() {
    closeModal('modal-cam-preview');
    if (!SosApp.previewCamera) return;
    await fetch('/api/cameras/switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            source: SosApp.previewCamera.source,
            name: SosApp.previewCamera.name,
            camera_type: SosApp.previewCamera.cameraType,
            save: true,
        }),
    }).catch(() => {});
    navigateScreen('cameras');
    showToast(`Reproduciendo ${SosApp.previewCamera.name} en vivo.`);
}

async function handleModalAddCamera(e) {
    e.preventDefault();
    const name = document.getElementById('dlg-cam-name').value.trim() || 'Nueva cámara';
    const source = document.getElementById('dlg-cam-source').value.trim() || '1';
    await fetch('/api/cameras/switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ source, name, camera_type: source === '0' ? 'integrada' : 'externa', save: true }),
    }).catch(() => {});
    closeModal('modal-add-camera');
    loadCameras();
    openModal('modal-saved');
}

/* ==========================================================================
   MICRÓFONO + DETECTOR DE GRITOS (>82% SOSTENIDO ~0.8s)
   ========================================================================== */
async function toggleMicrophone() {
    if (SosApp.micActive) {
        cancelAnimationFrame(SosApp.micRafId);
        SosApp.micStream?.getTracks().forEach(t => t.stop());
        SosApp.micCtx?.close().catch(() => {});
        SosApp.micActive = false;
        SosApp.screamSustainedStart = 0;
        document.getElementById('audio-fill').style.width = '0%';
        document.getElementById('audio-pct-txt').textContent = '0%';
        updateMicUI(false);
        return;
    }
    if (!navigator.mediaDevices?.getUserMedia) {
        showToast('Micrófono no soportado en este navegador.');
        return;
    }
    try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const Ctx = window.AudioContext || window.webkitAudioContext;
        const ctx = new Ctx();
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        ctx.createMediaStreamSource(stream).connect(analyser);

        SosApp.micStream = stream;
        SosApp.micCtx = ctx;
        SosApp.micAnalyser = analyser;
        SosApp.micActive = true;
        SosApp.permissions.microphone = true;
        updateMicUI(true);

        const buf = new Uint8Array(analyser.frequencyBinCount);
        const tick = () => {
            if (!SosApp.micActive) return;
            analyser.getByteTimeDomainData(buf);
            let sum = 0;
            for (let i = 0; i < buf.length; i++) {
                const v = (buf[i] - 128) / 128;
                sum += v * v;
            }
            const pct = Math.min(100, Math.round(Math.sqrt(sum / buf.length) * 300));
            document.getElementById('audio-fill').style.width = `${pct}%`;
            document.getElementById('audio-pct-txt').textContent = `${pct}%`;

            // Detección calibrada de grito / voz fuerte: > 75% sostenido por >= 500ms (0.5s)
            const now = Date.now();
            if (SosApp.threatDetectionEnabled && pct > 75) {
                if (!SosApp.screamSustainedStart) SosApp.screamSustainedStart = now;
                if (now - SosApp.screamSustainedStart >= 500) {
                    SosApp.screamAlertActive = true;
                    SosApp.screamHoldUntil = now + 6000;
                    SosApp.sirenSilenced = false;
                    triggerAlarmBannerAndSound('¡GRITO / VOZ MUY FUERTE DETECTADA (>75%)!');
                    SosApp.screamSustainedStart = 0;
                }
            } else {
                SosApp.screamSustainedStart = 0;
            }

            SosApp.micRafId = requestAnimationFrame(tick);
        };
        tick();
        showToast('Micrófono activo (detector de gritos calibrado).');
    } catch {
        updateMicUI(false);
        showToast('Permite el micrófono en el navegador.');
    }
}

function updateMicUI(on) {
    document.getElementById('btn-mic-power').classList.toggle('is-on', on);
    document.getElementById('ico-mic-power').textContent = on ? 'mic_off' : 'mic';
    document.getElementById('lbl-mic-power').textContent = on ? 'Apagar micrófono' : 'Encender micrófono';
    updateSensor('audio', on ? 'on' : 'idle', on ? 'ACTIVO' : 'INACTIVO');
}

/* ==========================================================================
   UBICACIÓN EN TIEMPO REAL + MAPA LEAFLET / OPENSTREETMAP
   ========================================================================== */
function initMap() {
    if (typeof L === 'undefined') return;
    try {
        const map = L.map('live-map').setView([-0.1807, -78.4678], 13);
        L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
            attribution: '&copy; OpenStreetMap',
            maxZoom: 19,
        }).addTo(map);
        SosApp.mapMarker = L.marker([-0.1807, -78.4678]).addTo(map);
        SosApp.map = map;
    } catch {}
}

function toggleLiveLocation(forceOn = false) {
    if (SosApp.gpsActive && !forceOn) {
        if (SosApp.gpsWatchId !== null) navigator.geolocation.clearWatch(SosApp.gpsWatchId);
        SosApp.gpsWatchId = null;
        SosApp.gpsActive = false;
        document.getElementById('btn-gps-toggle').classList.remove('is-active');
        document.getElementById('btn-gps-toggle').textContent = 'Activar ubicación en vivo';
        updateSensor('gps', 'idle', 'INACTIVO');
        fetch('/api/location', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ active: false }) }).catch(() => {});
        return;
    }
    if (!navigator.geolocation) { showToast('Geolocalización no soportada.'); return; }

    SosApp.gpsActive = true;
    SosApp.permissions.location = true;
    document.getElementById('btn-gps-toggle').classList.add('is-active');
    document.getElementById('btn-gps-toggle').textContent = 'Detener ubicación en vivo';
    updateSensor('gps', 'on', 'ACTIVO');

    SosApp.gpsWatchId = navigator.geolocation.watchPosition(async pos => {
        const { latitude, longitude, accuracy } = pos.coords;
        SosApp.coords = { lat: latitude, lng: longitude };
        document.getElementById('location-coords').textContent = `Lat: ${latitude.toFixed(5)} · Lng: ${longitude.toFixed(5)} (±${Math.round(accuracy)}m)`;

        if (SosApp.map) {
            SosApp.map.setView([latitude, longitude], 16);
            SosApp.mapMarker?.setLatLng([latitude, longitude]);
            if (SosApp.mapCircle) SosApp.map.removeLayer(SosApp.mapCircle);
            SosApp.mapCircle = L.circle([latitude, longitude], { radius: Math.min(accuracy, 250), color: '#22D3EE', fillColor: '#22D3EE', fillOpacity: 0.18 }).addTo(SosApp.map);
        }

        const now = Date.now();
        if (now - SosApp.lastGeocodeAt > 12000 || !SosApp.address.includes(',')) {
            SosApp.lastGeocodeAt = now;
            try {
                const r = await fetch(`https://nominatim.openstreetmap.org/reverse?format=json&lat=${latitude}&lon=${longitude}&zoom=16`, { headers: { 'Accept-Language': 'es' } });
                const d = await r.json();
                SosApp.address = d.display_name || `${latitude.toFixed(5)}, ${longitude.toFixed(5)}`;
            } catch {
                SosApp.address = `Ubicación (${latitude.toFixed(5)}, ${longitude.toFixed(5)})`;
            }
            document.getElementById('location-address').textContent = SosApp.address;
        }

        fetch('/api/location', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ active: true, address: SosApp.address, latitude, longitude }),
        }).catch(() => {});
    }, err => showToast(`GPS: ${err.message}`), { enableHighAccuracy: true, timeout: 10000, maximumAge: 5000 });
}

/* ==========================================================================
   CONTACTOS, PERFIL, PIN, PRIVACIDAD, TÉRMINOS, PERMISOS, ALERTAS
   ========================================================================== */
async function loadContacts() {
    try {
        const resp = await fetch('/api/contacts');
        if (!resp.ok) return;
        const contacts = (await resp.json()).contacts || [];
        document.getElementById('profile-contacts-count').textContent = `${contacts.length} contactos configurados`;
        const relMap = { police: 'Policía', firefighter: 'Bomberos', medical: 'Médico', other: 'Familiar' };
        const html = contacts.length ? contacts.map((c, i) => `
            <div class="contact-card-row">
                <div>
                    <div class="fw-700">${escapeHtml(c.name)}</div>
                    <div class="text-muted-sm">${escapeHtml(relMap[c.contact_type] || 'Familiar')} · ${escapeHtml(c.phone || 'Sin tel.')}</div>
                </div>
                ${i === 0 ? '<span class="badge-principal">Principal</span>' : ''}
            </div>
        `).join('') : '<div class="sos-card subtitle">Sin contactos registrados.</div>';
        document.getElementById('home-contacts-list').innerHTML = html;
        document.getElementById('contacts-full-stack').innerHTML = html;
    } catch {}
}

async function handleModalAddContact(e) {
    e.preventDefault();
    const name = document.getElementById('dlg-cont-name').value.trim();
    const phone = document.getElementById('dlg-cont-phone').value.trim();
    const rel = document.getElementById('dlg-cont-rel').value.trim().toLowerCase();
    const contactType = rel.includes('polic') ? 'police' : (rel.includes('bomb') ? 'firefighter' : (rel.includes('méd') || rel.includes('med') ? 'medical' : 'other'));
    await fetch('/api/contacts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, phone, contact_type: contactType }),
    }).catch(() => {});
    e.target.reset();
    document.getElementById('dlg-cont-rel').value = 'Familiar';
    closeModal('modal-add-contact');
    loadContacts();
    openModal('modal-saved');
}

function openEditProfileDialog() {
    document.getElementById('dlg-prof-name').value = SosApp.user.name;
    document.getElementById('dlg-prof-phone').value = SosApp.user.phone;
    document.getElementById('dlg-prof-postal').value = SosApp.user.postal;
    openModal('modal-edit-profile');
}

async function handleEditProfile(e) {
    e.preventDefault();
    const name = document.getElementById('dlg-prof-name').value.trim();
    const phone = document.getElementById('dlg-prof-phone').value.trim();
    const postal = document.getElementById('dlg-prof-postal').value.trim();
    await fetch('/api/profile/update', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: SosApp.user.id || 0, name, phone }),
    }).catch(() => {});
    SosApp.user.name = name;
    SosApp.user.phone = phone;
    SosApp.user.postal = postal;
    localStorage.setItem('seguridad_sos_user', JSON.stringify(SosApp.user));
    renderUserData();
    closeModal('modal-edit-profile');
    openModal('modal-saved');
}

async function handleChangePin(e) {
    e.preventDefault();
    await fetch('/api/profile/pin', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            user_id: SosApp.user.id || 0,
            current_pin: document.getElementById('dlg-pin-current').value.trim(),
            new_pin: document.getElementById('dlg-pin-new').value.trim(),
        }),
    }).catch(() => {});
    e.target.reset();
    closeModal('modal-change-pin');
    openModal('modal-saved');
}

function openPrivacyDialog() {
    renderPrivacyStates();
    openModal('modal-privacy');
}

function renderPrivacyStates() {
    const setRow = (id, on) => {
        const el = document.getElementById(id);
        el.textContent = on ? 'Permitido' : 'Sin activar';
        el.classList.toggle('active', on);
    };
    setRow('priv-cam-state', SosApp.permissions.camera || SosApp.cameraConnected);
    setRow('priv-mic-state', SosApp.permissions.microphone || SosApp.micActive);
    setRow('priv-gps-state', SosApp.permissions.location || SosApp.gpsActive);
}

const DEFAULT_LEGAL_TERMS_TEXT = `1. Aceptación de los términos
Al registrarte o utilizar la aplicación SEGURIDAD SOS, declaras haber leído, comprendido y aceptado íntegramente estos Términos y Condiciones. Si no estás de acuerdo con alguna disposición, no debes completar el registro ni utilizar el servicio.

2. Descripción del servicio móvil
SEGURIDAD SOS ofrece monitoreo local con cámara (OpenCV + MediaPipe), detección de movimientos bruscos, alertas sonoras, seguimiento de ubicación GPS y envío de alertas SOS a tus contactos de emergencia. Esta aplicación es un apoyo preventivo y no sustituye al 911.

3. Cuenta y seguridad
Eres responsable de resguardar tu teléfono móvil registrado y tu PIN de seguridad de 4 dígitos, así como de mantener actualizados tus contactos de emergencia.

4. Permisos del dispositivo
SEGURIDAD SOS solicita acceso a la cámara (análisis visual de amenazas), micrófono (detección de gritos o voz fuerte) y ubicación GPS (compartir tu ubicación durante alertas SOS). Puedes revocar estos permisos desde Ajustes > Privacidad y permisos.`;

async function openTermsViewerModal() {
    openModal('modal-terms-viewer');
    const scrollBox = document.getElementById('terms-modal-scroll');
    const titleEl = document.getElementById('terms-modal-title');
    const subEl = document.getElementById('terms-modal-subtitle');
    if (titleEl) titleEl.textContent = 'Términos y Condiciones';
    if (subEl) subEl.textContent = 'Versión móvil · Última actualización: 30/11/2026';
    if (scrollBox) {
        scrollBox.textContent = SosApp.termsData?.content || DEFAULT_LEGAL_TERMS_TEXT;
        scrollBox.scrollTop = 0;
    }
    await loadTerms();
    if (scrollBox && SosApp.termsData?.content) {
        scrollBox.textContent = SosApp.termsData.content;
    }
    if (subEl && SosApp.termsData?.subtitle) {
        subEl.textContent = SosApp.termsData.subtitle;
    }
}

async function loadTerms() {
    try {
        const resp = await fetch('/api/terms');
        if (!resp.ok) return;
        const terms = (await resp.json()).terms;
        SosApp.termsData = terms;
        const subEl = document.getElementById('terms-version-sub');
        const titleEl = document.getElementById('terms-title');
        const contentEl = document.getElementById('terms-content');
        if (subEl) subEl.textContent = terms.subtitle || `Versión vigente: ${terms.version || 'v1.0'}`;
        if (titleEl) titleEl.textContent = terms.title || 'Términos y Condiciones';
        if (contentEl) contentEl.textContent = terms.content || DEFAULT_LEGAL_TERMS_TEXT;
    } catch {}
}

async function handleAcceptTerms() {
    await fetch('/api/terms/accept', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: SosApp.user.id || 0, terms_id: SosApp.termsData?.id }),
    }).catch(() => {});
    const chk = document.getElementById('reg-terms-check');
    if (chk) chk.checked = true;
    openModal('modal-saved');
    if (!SosApp.isLoggedIn) {
        syncAuthVisibility();
        setAuthMode('register');
    }
}

const PERM_STEPS = [
    { step: 1, icon: 'videocam', title: 'Permitir acceso a la cámara', desc: 'Necesitamos la cámara para detectar manos, personas y violencia con IA.', cta: 'Permitir cámara' },
    { step: 2, icon: 'mic', title: 'Permitir acceso al micrófono', desc: 'Activa el micrófono para medir nivel de audio y detectar gritos.', cta: 'Permitir micrófono' },
    { step: 3, icon: 'location_on', title: 'Permitir ubicación en vivo', desc: 'Comparte tu posición aproximada en el mapa al activar alertas SOS.', cta: 'Permitir ubicación' },
];

function renderPermissionWizard() {
    const cfg = PERM_STEPS[SosApp.permStep - 1] || PERM_STEPS[0];
    document.getElementById('perm-step-tag').textContent = `Paso ${cfg.step} de 3`;
    document.getElementById('perm-icon').textContent = cfg.icon;
    document.getElementById('perm-title').textContent = cfg.title;
    document.getElementById('perm-desc').textContent = cfg.desc;
    document.getElementById('btn-perm-allow').textContent = cfg.cta;
    for (let i = 1; i <= 3; i++) {
        document.getElementById(`perm-seg-${i}`).className = 'perm-seg ' + (i < cfg.step ? 'done' : (i === cfg.step ? 'active' : ''));
    }
}

async function handlePermAllow() {
    if (SosApp.permStep === 1) SosApp.permissions.camera = true;
    else if (SosApp.permStep === 2) { if (!SosApp.micActive) await toggleMicrophone(); SosApp.permissions.microphone = true; }
    else { toggleLiveLocation(true); SosApp.permissions.location = true; }
    advancePermStep();
}

function advancePermStep() {
    if (SosApp.permStep < 3) {
        SosApp.permStep += 1;
        renderPermissionWizard();
    } else {
        SosApp.permStep = 1;
        renderPermissionWizard();
        navigateScreen('home');
        openModal('modal-saved');
    }
}

async function pollAlerts() {
    try {
        const resp = await fetch('/api/alerts?limit=15');
        if (!resp.ok) return;
        const alerts = (await resp.json()).alerts || [];
        document.getElementById('incidents-count-pill').textContent = `${alerts.length} eventos`;
        const html = alerts.length ? alerts.slice(0, 8).map(ev => {
            const sev = (ev.severity_level || ev.threat_status || 'medium').toLowerCase();
            const isCrit = sev === 'critical' || sev === 'high' || sev === 'alert';
            return `
                <div class="alert-row-item ${isCrit ? 'crit' : ''}">
                    <div>
                        <div class="fw-700">${escapeHtml(ev.category_name || ev.detection_type)}</div>
                        <div class="text-muted-sm">${escapeHtml(ev.camera_name || 'Cámara')} · ${String(ev.detected_at || '').slice(11, 19)}</div>
                    </div>
                    <span class="pill-indigo">${escapeHtml(sev.toUpperCase())}</span>
                </div>
            `;
        }).join('') : '<div class="text-muted-sm">Sin alertas recientes.</div>';
        document.getElementById('home-alerts-list').innerHTML = html;
        const ded = document.getElementById('ded-alerts-list');
        if (ded) ded.innerHTML = html;
    } catch {}
}

function updateSensor(name, state, label) {
    const topPill = document.getElementById(`top-pill-${name}`);
    const topTxt = document.getElementById(`top-${name}-txt`);
    if (topPill && topTxt) {
        topPill.className = 'sensor-pill ' + (state === 'on' ? 'on' : (state === 'off' ? 'off' : ''));
        topTxt.textContent = label;
    }
    const circ = document.getElementById(`sensor-${name}`);
    const circTxt = document.getElementById(`sensor-${name}-state`);
    if (circ && circTxt) {
        circ.className = `circle-sensor is-${state}`;
        circTxt.textContent = label;
    }
}

function openModal(id) { document.getElementById(id)?.classList.remove('hidden'); }
function closeModal(id) { document.getElementById(id)?.classList.add('hidden'); }
function showToast(msg) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(window._t);
    window._t = setTimeout(() => el.classList.remove('show'), 3200);
}
function escapeHtml(txt) {
    return String(txt ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
