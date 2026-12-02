"""
=============================================================================
SEGURIDAD SOS ("Tu tranquilidad empieza aquí") — APP MÓVIL EN KIVY PURO
=============================================================================
Sistema de diseño exacto:
  Fondo principal:        #0D1543 (0.051, 0.082, 0.263, 1)
  Tarjetas / inputs:      #1C2A6C (0.110, 0.165, 0.424, 1)
  Bordes sutiles:         #344799 (0.204, 0.278, 0.600, 1)
  Botones CTA / filtros:  #E11659 (0.882, 0.086, 0.349, 1)
  Tarjeta SOS / nav act:  #5B179B (0.357, 0.090, 0.608, 1)
  Botón circular SOS:     #E61C45 (0.902, 0.110, 0.271, 1)
  Acentos / switches:     #22D3EE (0.133, 0.827, 0.933, 1)
  Llamar 911 / sec CTA:   #1D74D8 (0.114, 0.455, 0.847, 1)

Conectada a api_server.py (http://localhost:5000) y estrictamente a las
12 tablas originales de PostgreSQL.
"""

import io
import json
import os
import threading
import time
from pathlib import Path

try:
    import winsound
except Exception:
    winsound = None

import requests
from kivy.app import App
from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.core.window import Window
from kivy.effects.scroll import ScrollEffect
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, NumericProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.screenmanager import NoTransition, Screen
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import platform

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:5000").rstrip("/")
SESSION_FILE = Path(__file__).resolve().parent / ".session.json"

DEFAULT_TERMS_CONTENT = (
    "1. Aceptación de los términos\n"
    "Al registrarte o utilizar la aplicación SEGURIDAD SOS, declaras haber leído, comprendido y "
    "aceptado íntegramente estos Términos y Condiciones. Si no estás de acuerdo con alguna "
    "disposición, no debes completar el registro ni utilizar el servicio.\n\n"
    "2. Descripción del servicio móvil\n"
    "SEGURIDAD SOS ofrece monitoreo local con cámara (OpenCV + MediaPipe), detección de "
    "movimientos bruscos, alertas sonoras, seguimiento de ubicación GPS y envío de alertas SOS "
    "a tus contactos de emergencia. Esta aplicación es una herramienta de apoyo preventivo y no "
    "sustituye al 911.\n\n"
    "3. Cuenta y seguridad\n"
    "Eres responsable de mantener la confidencialidad de tu teléfono registrado y tu PIN de "
    "seguridad de 4 dígitos, así como de mantener actualizados tus contactos de emergencia.\n\n"
    "4. Permisos del dispositivo\n"
    "Para operar en tiempo real, SEGURIDAD SOS solicita acceso a cámara (análisis visual de "
    "amenazas), micrófono (detección de gritos o voz fuerte) y ubicación GPS (compartir tu "
    "posición aproximada en alertas SOS). Puedes gestionarlos en Ajustes > Privacidad y permisos."
)

if platform in ("win", "linux", "macosx"):
    Window.size = (414, 840)
    Window.clearcolor = (0.051, 0.082, 0.263, 1)


# Paleta exacta SEGURIDAD SOS
C_NAVY = (0.051, 0.082, 0.263, 1)       # #0D1543
C_CARD = (0.110, 0.165, 0.424, 1)       # #1C2A6C
C_BORDER = (0.204, 0.278, 0.600, 1)     # #344799
C_PINK = (0.882, 0.086, 0.349, 1)       # #E11659
C_PURPLE = (0.357, 0.090, 0.608, 1)     # #5B179B
C_CRIMSON = (0.902, 0.110, 0.271, 1)    # #E61C45
C_CYAN = (0.133, 0.827, 0.933, 1)       # #22D3EE
C_BLUE = (0.114, 0.455, 0.847, 1)       # #1D74D8
C_WHITE = (1, 1, 1, 1)
C_SOFT = (0.72, 0.77, 0.91, 1)
C_MUTED = (0.56, 0.63, 0.83, 1)


KV = """
#:import dp kivy.metrics.dp
#:import ScrollEffect kivy.effects.scroll.ScrollEffect
#:import NoTransition kivy.uix.screenmanager.NoTransition

<SmoothScrollView@ScrollView>:
    do_scroll_x: False
    do_scroll_y: True
    bar_width: dp(8)
    bar_color: 0.133, 0.827, 0.933, 0.85
    bar_inactive_color: 0.204, 0.278, 0.600, 0.45
    scroll_type: ['bars', 'content']
    effect_cls: ScrollEffect

<HexLogo@Widget>:
    size_hint: None, None
    size: dp(32), dp(32)
    canvas:
        Color:
            rgba: 0.133, 0.827, 0.933, 0.12
        Mesh:
            vertices: [self.x + dp(16), self.y + dp(30), 0, 0, self.x + dp(29), self.y + dp(23), 0, 0, self.x + dp(29), self.y + dp(9), 0, 0, self.x + dp(16), self.y + dp(2), 0, 0, self.x + dp(3), self.y + dp(9), 0, 0, self.x + dp(3), self.y + dp(23), 0, 0]
            indices: [0, 1, 2, 0, 2, 3, 0, 3, 4, 0, 4, 5]
            mode: 'triangles'
        Color:
            rgba: 0.133, 0.827, 0.933, 1
        Line:
            points: [self.x + dp(16), self.y + dp(30), self.x + dp(29), self.y + dp(23), self.x + dp(29), self.y + dp(9), self.x + dp(16), self.y + dp(2), self.x + dp(3), self.y + dp(9), self.x + dp(3), self.y + dp(23)]
            close: True
            width: dp(1.8)

<SosCard@BoxLayout>:
    orientation: 'vertical'
    padding: dp(16)
    spacing: dp(10)
    size_hint_y: None
    height: self.minimum_height
    card_rgba: 0.110, 0.165, 0.424, 1
    border_rgba: 0.204, 0.278, 0.600, 1
    canvas.before:
        Color:
            rgba: self.card_rgba
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(18)]
        Color:
            rgba: self.border_rgba
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(18))
            width: 1

<PinkPillBtn@Button>:
    background_normal: ''
    background_down: ''
    background_color: 0, 0, 0, 0
    color: 1, 1, 1, 1
    bold: True
    font_size: '13.5sp'
    size_hint_y: None
    height: dp(46)
    btn_rgba: 0.882, 0.086, 0.349, 1
    canvas.before:
        Color:
            rgba: self.btn_rgba if self.state == 'normal' else (self.btn_rgba[0]*0.82, self.btn_rgba[1]*0.82, self.btn_rgba[2]*0.82, 1)
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(23)]

<SosInput@TextInput>:
    multiline: False
    size_hint_y: None
    height: dp(44)
    padding: [dp(14), dp(11)]
    background_normal: ''
    background_active: ''
    background_color: 0.110, 0.165, 0.424, 1
    foreground_color: 1, 1, 1, 1
    hint_text_color: 0.56, 0.63, 0.83, 1
    cursor_color: 0.133, 0.827, 0.933, 1
    font_size: '13.5sp'

<OtpCircle@TextInput>:
    multiline: False
    size_hint: None, None
    size: dp(46), dp(46)
    halign: 'center'
    padding: [0, dp(11)]
    font_size: '16sp'
    background_normal: ''
    background_active: ''
    background_color: 0, 0, 0, 0
    foreground_color: 1, 1, 1, 1
    hint_text_color: 0.56, 0.63, 0.83, 1
    cursor_color: 0.133, 0.827, 0.933, 1
    canvas.before:
        Color:
            rgba: 0.110, 0.165, 0.424, 1
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(23)]
        Color:
            rgba: 0.204, 0.278, 0.600, 1
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(23))
            width: 1.2

<CyanSwitchBtn@Button>:
    is_on: True
    background_normal: ''
    background_down: ''
    background_color: 0, 0, 0, 0
    size_hint: None, None
    size: dp(50), dp(28)
    canvas.before:
        Color:
            rgba: (0.133, 0.827, 0.933, 0.30) if self.is_on else (0.051, 0.082, 0.263, 1)
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(14)]
        Color:
            rgba: (0.133, 0.827, 0.933, 1) if self.is_on else (0.204, 0.278, 0.600, 1)
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(14))
            width: 1.2
        Color:
            rgba: (0.133, 0.827, 0.933, 1) if self.is_on else (0.72, 0.77, 0.91, 1)
        Ellipse:
            pos: (self.x + dp(25), self.y + dp(4)) if self.is_on else (self.x + dp(4), self.y + dp(4))
            size: dp(20), dp(20)

<BottomNavTab@Button>:
    background_normal: ''
    background_down: ''
    background_color: 0, 0, 0, 0
    is_active: False
    bold: True
    font_size: '11.5sp'
    color: (0.133, 0.827, 0.933, 1) if self.is_active else (0.72, 0.77, 0.91, 1)
    canvas.before:
        Color:
            rgba: (0.357, 0.090, 0.608, 1) if self.is_active else (0, 0, 0, 0)
        RoundedRectangle:
            pos: (self.x + dp(4), self.y + dp(6))
            size: (self.width - dp(8), self.height - dp(12))
            radius: [dp(18)]

<AuthTabBtn@Button>:
    background_normal: ''
    background_down: ''
    background_color: 0, 0, 0, 0
    is_active: False
    bold: True
    font_size: '12sp'
    color: (1, 1, 1, 1) if self.is_active else (0.68, 0.74, 0.88, 1)
    canvas.after:
        Color:
            rgba: (0.882, 0.086, 0.349, 1) if self.is_active else (0.204, 0.278, 0.600, 0.45)
        Rectangle:
            pos: self.pos
            size: self.width, dp(3) if self.is_active else dp(1)

<BrusquedadBar@Widget>:
    pct: 0
    threshold: 65
    is_threat: False
    size_hint_y: None
    height: dp(12)
    canvas:
        Color:
            rgba: 0.051, 0.082, 0.263, 1
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(6)]
        Color:
            rgba: (0.902, 0.110, 0.271, 1) if (self.is_threat or self.pct >= self.threshold) else ((0.96, 0.62, 0.04, 1) if self.pct >= 42 else (0.133, 0.827, 0.933, 1))
        RoundedRectangle:
            pos: self.pos
            size: (max(dp(4), self.width * min(100, max(0, self.pct)) / 100.0) if self.pct > 0 else 0), self.height
            radius: [dp(6)]
        Color:
            rgba: 1, 1, 1, 0.95
        Rectangle:
            pos: self.x + self.width * (self.threshold / 100.0), self.y - dp(2)
            size: dp(2), self.height + dp(4)

<StatusPill@Label>:
    is_on: False
    bold: True
    font_size: '10sp'
    color: (0.133, 0.827, 0.933, 1) if self.is_on else (0.72, 0.77, 0.91, 1)
    size_hint_y: None
    height: dp(24)
    canvas.before:
        Color:
            rgba: (0.110, 0.165, 0.424, 1)
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [dp(12)]
        Color:
            rgba: (0.133, 0.827, 0.933, 0.9) if self.is_on else (0.204, 0.278, 0.600, 1)
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(12))
            width: 1

ScreenManager:
    id: root_sm
    AuthScreen:
        name: 'auth'
    RecoverScreen:
        name: 'recover'
    PermissionsScreen:
        name: 'permissions'
    MainAppScreen:
        name: 'main'

# ==========================================================================
# 01 · INICIAR SESIÓN  |  02 · CREAR CUENTA (Scroll suave sin rebote)
# ==========================================================================
<AuthScreen>:
    BoxLayout:
        orientation: 'vertical'
        padding: [dp(20), dp(18), dp(20), dp(10)]
        spacing: dp(10)

        BoxLayout:
            size_hint_y: None
            height: dp(40)
            spacing: dp(10)
            HexLogo:
                pos_hint: {'center_y': 0.5}
            BoxLayout:
                orientation: 'vertical'
                Label:
                    text: "SEGURIDAD SOS"
                    bold: True
                    font_size: '15sp'
                    halign: 'left'
                    text_size: self.size
                    color: 1, 1, 1, 1
                Label:
                    text: "Tu tranquilidad empieza aquí"
                    font_size: '11sp'
                    halign: 'left'
                    text_size: self.size
                    color: 0.72, 0.77, 0.91, 1

        BoxLayout:
            size_hint_y: None
            height: dp(42)
            AuthTabBtn:
                text: "INICIAR SESIÓN"
                is_active: app.auth_tab == 'login'
                on_release: app.set_auth_tab('login')
            AuthTabBtn:
                text: "CREAR CUENTA"
                is_active: app.auth_tab == 'register'
                on_release: app.set_auth_tab('register')

        ScreenManager:
            id: auth_sm
            transition: NoTransition()

            # --- 01 · LOGIN ---
            Screen:
                name: 'login'
                SmoothScrollView:
                    BoxLayout:
                        orientation: 'vertical'
                        padding: [0, dp(8), 0, dp(24)]
                        spacing: dp(10)
                        size_hint_y: None
                        height: self.minimum_height

                        Label:
                            text: "Bienvenido de nuevo"
                            bold: True
                            font_size: '22sp'
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(30)
                        Label:
                            text: "Ingresa para estar cerca de quienes te cuidan."
                            font_size: '12.5sp'
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(22)

                        Label:
                            text: "TELÉFONO MÓVIL"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(18)
                        SosInput:
                            id: login_phone
                            hint_text: "+593 99 000 0000"

                        Label:
                            text: "PIN DE SEGURIDAD · 4 DÍGITOS"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(18)
                        SosInput:
                            id: login_pin
                            hint_text: "••••"
                            password: True

                        BoxLayout:
                            size_hint_y: None
                            height: dp(30)
                            spacing: dp(6)
                            CheckBox:
                                size_hint: None, None
                                size: dp(26), dp(26)
                                pos_hint: {'center_y': 0.5}
                                active: app.remember_me
                                on_active: app.remember_me = self.active
                            Label:
                                text: "Recuérdame"
                                font_size: '12sp'
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                            Button:
                                text: "¿Olvidaste tu PIN?"
                                size_hint_x: None
                                width: dp(135)
                                background_normal: ''
                                background_color: 0, 0, 0, 0
                                color: 0.133, 0.827, 0.933, 1
                                font_size: '12sp'
                                bold: True
                                halign: 'right'
                                text_size: self.size
                                on_release: app.goto_root('recover')

                        PinkPillBtn:
                            text: "Iniciar sesión"
                            on_release: app.do_login(login_phone.text, login_pin.text)

                        SosCard:
                            padding: dp(12)
                            Label:
                                text: "Tu información está protegida. Tu seguridad siempre es nuestra prioridad."
                                font_size: '12sp'
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: (self.width, None)
                                size_hint_y: None
                                height: self.texture_size[1] + dp(4)

            # --- 02 · REGISTRO ---
            Screen:
                name: 'register'
                SmoothScrollView:
                    BoxLayout:
                        orientation: 'vertical'
                        padding: [0, dp(8), 0, dp(28)]
                        spacing: dp(9)
                        size_hint_y: None
                        height: self.minimum_height

                        Label:
                            text: "Crea tu cuenta"
                            bold: True
                            font_size: '22sp'
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(28)
                        Label:
                            text: "Un paso más cerca de sentirte seguro."
                            font_size: '12.5sp'
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(20)

                        Label:
                            text: "NOMBRE COMPLETO"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(16)
                        SosInput:
                            id: reg_name
                            hint_text: "Nombre y apellido"

                        Label:
                            text: "TELÉFONO MÓVIL"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(16)
                        SosInput:
                            id: reg_phone
                            hint_text: "+593 99 000 0000"

                        Label:
                            text: "CÓDIGO POSTAL"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(16)
                        SosInput:
                            id: reg_postal
                            text: "170150"
                            hint_text: "170150"

                        Label:
                            text: "PIN DE SEGURIDAD · 4 DÍGITOS"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(16)
                        SosInput:
                            id: reg_pin
                            hint_text: "Crea tu PIN"
                            password: True

                        Label:
                            text: "CÓDIGO DE INVITACIÓN (OPCIONAL)"
                            font_size: '10.5sp'
                            bold: True
                            color: 0.72, 0.77, 0.91, 1
                            halign: 'left'
                            text_size: self.size
                            size_hint_y: None
                            height: dp(16)
                        SosInput:
                            id: reg_invite
                            hint_text: "Ingresa tu código"

                        BoxLayout:
                            size_hint_y: None
                            height: dp(28)
                            spacing: dp(6)
                            CheckBox:
                                size_hint: None, None
                                size: dp(26), dp(26)
                                pos_hint: {'center_y': 0.5}
                                active: app.remember_me
                                on_active: app.remember_me = self.active
                            Label:
                                text: "Recuérdame en este dispositivo"
                                font_size: '12sp'
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size

                        SosCard:
                            padding: dp(10)
                            spacing: dp(6)
                            BoxLayout:
                                size_hint_y: None
                                height: dp(32)
                                spacing: dp(8)
                                CheckBox:
                                    id: reg_terms_cb
                                    size_hint: None, None
                                    size: dp(28), dp(28)
                                    pos_hint: {'center_y': 0.5}
                                    active: app.terms_accepted
                                    on_active: app.terms_accepted = self.active
                                Label:
                                    text: "Acepto los Términos y Condiciones"
                                    color: 1, 1, 1, 1
                                    font_size: '12.5sp'
                                    halign: 'left'
                                    valign: 'middle'
                                    text_size: self.size
                            Button:
                                text: "VER TÉRMINOS Y CONDICIONES"
                                background_normal: ''
                                background_color: 0, 0, 0, 0
                                color: 0.133, 0.827, 0.933, 1
                                bold: True
                                font_size: '11.5sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(26)
                                on_release: app.open_terms_viewer_dialog()
                            Label:
                                text: "Obligatorio para crear tu cuenta."
                                font_size: '10.5sp'
                                color: 0.56, 0.63, 0.83, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(16)

                        PinkPillBtn:
                            text: "Crear mi cuenta SOS"
                            on_release: app.do_register(reg_name.text, reg_phone.text, reg_postal.text, reg_pin.text)

        Label:
            text: app.toast_text
            size_hint_y: None
            height: dp(22) if app.toast_text else 0
            opacity: 1 if app.toast_text else 0
            font_size: '11.5sp'
            color: 0.133, 0.827, 0.933, 1

# ==========================================================================
# 08 · RECUPERAR ACCESO (6 CAMPOS CIRCULARES + NUEVO PIN)
# ==========================================================================
<RecoverScreen>:
    SmoothScrollView:
        BoxLayout:
            orientation: 'vertical'
            padding: dp(20)
            spacing: dp(12)
            size_hint_y: None
            height: self.minimum_height

            Button:
                text: "< Volver a Iniciar sesión"
                background_normal: ''
                background_color: 0, 0, 0, 0
                color: 0.133, 0.827, 0.933, 1
                font_size: '13sp'
                bold: True
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(30)
                on_release: app.goto_root('auth')

            Label:
                text: "Recuperar acceso"
                bold: True
                font_size: '22sp'
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(30)

            Label:
                text: "TELÉFONO MÓVIL"
                font_size: '10.5sp'
                bold: True
                color: 0.72, 0.77, 0.91, 1
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(18)
            SosInput:
                id: rec_phone
                hint_text: "+593 99 000 0000"

            PinkPillBtn:
                text: "Enviar código"
                btn_rgba: 0.114, 0.455, 0.847, 1
                on_release: app.fill_demo_otp()

            Label:
                text: "CÓDIGO DE 6 DÍGITOS"
                font_size: '10.5sp'
                bold: True
                color: 0.72, 0.77, 0.91, 1
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(18)

            BoxLayout:
                size_hint_y: None
                height: dp(52)
                spacing: dp(10)
                OtpCircle:
                    id: otp_1
                    hint_text: "•"
                OtpCircle:
                    id: otp_2
                    hint_text: "•"
                OtpCircle:
                    id: otp_3
                    hint_text: "•"
                OtpCircle:
                    id: otp_4
                    hint_text: "•"
                OtpCircle:
                    id: otp_5
                    hint_text: "•"
                OtpCircle:
                    id: otp_6
                    hint_text: "•"

            Label:
                text: "NUEVO PIN · 4 DÍGITOS"
                font_size: '10.5sp'
                bold: True
                color: 0.72, 0.77, 0.91, 1
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(18)
            SosInput:
                id: rec_new_pin
                hint_text: "••••"
                password: True

            PinkPillBtn:
                text: "Guardar PIN"
                on_release: app.do_recover_pin(rec_phone.text, rec_new_pin.text)

# ==========================================================================
# 14, 15 y 16 · FLUJO DE PERMISOS (PASO 1 DE 3 -> 3 DE 3)
# ==========================================================================
<PermissionsScreen>:
    BoxLayout:
        orientation: 'vertical'
        padding: dp(22)
        spacing: dp(16)

        Widget:
            size_hint_y: 0.2

        SosCard:
            padding: dp(22)
            spacing: dp(14)

            Label:
                text: app.perm_step_label
                font_size: '12.5sp'
                bold: True
                color: 0.133, 0.827, 0.933, 1
                halign: 'left'
                text_size: self.size
                size_hint_y: None
                height: dp(20)

            BoxLayout:
                size_hint_y: None
                height: dp(7)
                spacing: dp(8)
                Widget:
                    canvas:
                        Color:
                            rgba: (0.133, 0.827, 0.933, 1) if app.perm_step > 1 else (0.882, 0.086, 0.349, 1)
                        RoundedRectangle:
                            pos: self.pos
                            size: self.size
                            radius: [dp(3.5)]
                Widget:
                    canvas:
                        Color:
                            rgba: (0.133, 0.827, 0.933, 1) if app.perm_step > 2 else ((0.882, 0.086, 0.349, 1) if app.perm_step == 2 else (0.051, 0.082, 0.263, 1))
                        RoundedRectangle:
                            pos: self.pos
                            size: self.size
                            radius: [dp(3.5)]
                Widget:
                    canvas:
                        Color:
                            rgba: (0.882, 0.086, 0.349, 1) if app.perm_step == 3 else (0.051, 0.082, 0.263, 1)
                        RoundedRectangle:
                            pos: self.pos
                            size: self.size
                            radius: [dp(3.5)]

            Label:
                text: app.perm_title
                bold: True
                font_size: '20sp'
                halign: 'center'
                text_size: (self.width, None)
                size_hint_y: None
                height: self.texture_size[1] + dp(8)

            Label:
                text: app.perm_desc
                font_size: '13sp'
                color: 0.72, 0.77, 0.91, 1
                halign: 'center'
                text_size: (self.width, None)
                size_hint_y: None
                height: self.texture_size[1] + dp(8)

            PinkPillBtn:
                text: app.perm_cta
                on_release: app.allow_current_permission()

            Button:
                text: "Ahora no"
                background_normal: ''
                background_color: 0, 0, 0, 0
                color: 0.133, 0.827, 0.933, 1
                font_size: '13sp'
                bold: True
                size_hint_y: None
                height: dp(34)
                on_release: app.next_permission_step()

        Widget:
            size_hint_y: 0.3

# ==========================================================================
# APP PRINCIPAL CON BARRA SUPERIOR, 3 PESTAÑAS INFERIORES Y DRAWER (11)
# ==========================================================================
<MainAppScreen>:
    FloatLayout:
        BoxLayout:
            orientation: 'vertical'
            size_hint: 1, 1

            # Banner Global de Alarma (Violencia / Movimiento Brusco Detectado)
            BoxLayout:
                size_hint_y: None
                height: dp(60) if app.threat_detected else 0
                opacity: 1 if app.threat_detected else 0
                disabled: not app.threat_detected
                padding: [dp(12), dp(8)]
                spacing: dp(8)
                canvas.before:
                    Color:
                        rgba: 0.902, 0.110, 0.271, 1
                    Rectangle:
                        pos: self.pos
                        size: self.size
                BoxLayout:
                    orientation: 'vertical'
                    Label:
                        text: "¡ALERTA DE AMENAZA DETECTADA!"
                        bold: True
                        font_size: '12sp'
                        halign: 'left'
                        text_size: self.size
                        color: 1, 1, 1, 1
                    Label:
                        text: app.alarm_reason
                        font_size: '10.5sp'
                        halign: 'left'
                        text_size: self.size
                        color: 1, 0.92, 0.94, 1
                PinkPillBtn:
                    text: "Silenciar"
                    size_hint_x: None
                    width: dp(92)
                    height: dp(36)
                    font_size: '11.5sp'
                    btn_rgba: 0.051, 0.082, 0.263, 1
                    on_release: app.silence_alarm()

            # Cabecera SEGURIDAD SOS + botón Menú Drawer
            BoxLayout:
                size_hint_y: None
                height: dp(58)
                padding: [dp(16), dp(8)]
                spacing: dp(10)
                HexLogo:
                    pos_hint: {'center_y': 0.5}
                BoxLayout:
                    orientation: 'vertical'
                    Label:
                        text: "SEGURIDAD SOS"
                        bold: True
                        font_size: '14sp'
                        halign: 'left'
                        text_size: self.size
                    Label:
                        text: "Tu tranquilidad empieza aquí"
                        font_size: '10.5sp'
                        color: 0.72, 0.77, 0.91, 1
                        halign: 'left'
                        text_size: self.size
                Button:
                    text: "≡"
                    font_size: '24sp'
                    bold: True
                    size_hint: None, None
                    size: dp(40), dp(40)
                    pos_hint: {'center_y': 0.5}
                    background_normal: ''
                    background_color: 0, 0, 0, 0
                    color: 1, 1, 1, 1
                    on_release: app.toggle_drawer(True)
                    canvas.before:
                        Color:
                            rgba: 0.110, 0.165, 0.424, 1
                        Ellipse:
                            pos: self.pos
                            size: self.size

            # Barra de estado de sensores (CAM / GPS / AUDIO) igual a localhost:5000
            BoxLayout:
                size_hint_y: None
                height: dp(30)
                padding: [dp(16), 0, dp(16), dp(6)]
                spacing: dp(8)
                StatusPill:
                    text: "CAM: " + app.sensor_cam_txt
                    is_on: app.camera_connected
                StatusPill:
                    text: "GPS: " + app.sensor_gps_txt
                    is_on: app.gps_active
                StatusPill:
                    text: "AUDIO: " + app.sensor_audio_txt
                    is_on: app.audio_active

            # Vistas internas (03, 04, 05, 06, 07, 09, 10)
            ScreenManager:
                id: inner_sm

                # --- 03 · INICIO / SOS ---
                Screen:
                    name: 'home'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: [dp(16), dp(6), dp(16), dp(18)]
                            spacing: dp(14)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Hola, " + app.first_name
                                bold: True
                                font_size: '23sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(30)
                            Label:
                                text: "Tu red de apoyo está contigo."
                                font_size: '12.5sp'
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(18)

                            # Tarjeta Morada SOS (#5B179B) + Botón Rojo Circular (#E61C45)
                            SosCard:
                                card_rgba: 0.357, 0.090, 0.608, 1
                                border_rgba: 0.55, 0.30, 0.85, 0.5
                                padding: dp(18)
                                spacing: dp(8)

                                FloatLayout:
                                    size_hint_y: None
                                    height: dp(164)

                                    Widget:
                                        size_hint: None, None
                                        size: dp(158), dp(158)
                                        pos_hint: {'center_x': 0.5, 'center_y': 0.5}
                                        canvas:
                                            Color:
                                                rgba: 1, 1, 1, 0.25
                                            Line:
                                                circle: (self.center_x, self.center_y, dp(74))
                                                width: dp(3)
                                            Color:
                                                rgba: 0.133, 0.827, 0.933, 1
                                            Line:
                                                circle: (self.center_x, self.center_y, dp(74), 0, app.sos_progress * 360)
                                                width: dp(4)

                                    Button:
                                        text: "SOS"
                                        bold: True
                                        font_size: '28sp'
                                        size_hint: None, None
                                        size: dp(134), dp(134)
                                        pos_hint: {'center_x': 0.5, 'center_y': 0.5}
                                        background_normal: ''
                                        background_down: ''
                                        background_color: 0, 0, 0, 0
                                        color: 1, 1, 1, 1
                                        on_press: app.start_sos_hold()
                                        on_release: app.cancel_sos_hold()
                                        canvas.before:
                                            Color:
                                                rgba: 0.902, 0.110, 0.271, 1
                                            Ellipse:
                                                pos: self.pos
                                                size: self.size

                                Label:
                                    text: "Pedir ayuda"
                                    bold: True
                                    font_size: '17sp'
                                    size_hint_y: None
                                    height: dp(24)
                                Label:
                                    text: app.sos_hold_text
                                    font_size: '12.5sp'
                                    color: 0.88, 0.84, 1, 1
                                    size_hint_y: None
                                    height: dp(18)
                                Label:
                                    text: "Envía una alerta y tu ubicación a tus contactos."
                                    font_size: '11.5sp'
                                    color: 0.82, 0.77, 0.96, 1
                                    size_hint_y: None
                                    height: dp(18)

                            Label:
                                text: "ACCESOS RÁPIDOS"
                                font_size: '11sp'
                                bold: True
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(18)

                            BoxLayout:
                                size_hint_y: None
                                height: dp(76)
                                spacing: dp(10)
                                PinkPillBtn:
                                    text: "Llamar al 911"
                                    height: dp(72)
                                    btn_rgba: 0.114, 0.455, 0.847, 1
                                    on_release: app.show_toast("Llamando al 911...")
                                PinkPillBtn:
                                    text: "Compartir ubicación"
                                    height: dp(72)
                                    btn_rgba: 0.357, 0.090, 0.608, 1
                                    on_release: app.share_location_action()

                            # Tarjeta de Monitoreo en vivo + Medidor de Brusquedad + Ubicación
                            SosCard:
                                padding: dp(12)
                                spacing: dp(8)
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(22)
                                    Label:
                                        text: "EN VIVO · " + app.active_camera_name
                                        bold: True
                                        font_size: '12sp'
                                        color: 0.133, 0.827, 0.933, 1
                                        halign: 'left'
                                        text_size: self.size
                                    Label:
                                        text: app.fps_text
                                        bold: True
                                        font_size: '11sp'
                                        color: 0.72, 0.77, 0.91, 1
                                        size_hint_x: None
                                        width: dp(58)
                                        halign: 'right'
                                        text_size: self.size
                                Image:
                                    id: home_live_img
                                    size_hint_y: None
                                    height: dp(170)
                                    fit_mode: 'contain'
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(20)
                                    Label:
                                        text: app.brusquedad_label
                                        bold: True
                                        font_size: '12sp'
                                        color: (0.902, 0.110, 0.271, 1) if app.threat_detected else (1, 1, 1, 1)
                                        halign: 'left'
                                        text_size: self.size
                                    Label:
                                        text: app.action_class_text
                                        bold: True
                                        font_size: '11sp'
                                        color: (0.902, 0.110, 0.271, 1) if app.action_class_text == 'ATAQUE' else ((0.063, 0.725, 0.506, 1) if app.action_class_text == 'SALUDO' else (0.133, 0.827, 0.933, 1))
                                        size_hint_x: None
                                        width: dp(72)
                                        halign: 'right'
                                        text_size: self.size
                                BrusquedadBar:
                                    pct: app.brusquedad_pct
                                    threshold: app.brusquedad_threshold
                                    is_threat: app.threat_detected
                                Label:
                                    text: app.ai_status_text
                                    font_size: '11.5sp'
                                    color: 0.72, 0.77, 0.91, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(18)
                                Label:
                                    text: "GPS: " + app.location_text
                                    font_size: '11sp'
                                    color: 0.133, 0.827, 0.933, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(18)
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(36)
                                    spacing: dp(8)
                                    PinkPillBtn:
                                        text: "Integrada (0)"
                                        height: dp(34)
                                        font_size: '11sp'
                                        btn_rgba: 0.357, 0.090, 0.608, 1
                                        on_release: app.quick_switch_camera('0', 'Cámara integrada (0)', 'integrada')
                                    PinkPillBtn:
                                        text: "Externa (1)"
                                        height: dp(34)
                                        font_size: '11sp'
                                        btn_rgba: 0.114, 0.455, 0.847, 1
                                        on_release: app.quick_switch_camera('1', 'Cámara externa USB (1)', 'externa')
                                    PinkPillBtn:
                                        text: "Detener IA" if app.threat_detection_enabled else "Activar IA"
                                        height: dp(34)
                                        font_size: '11sp'
                                        on_release: app.toggle_detection()

                            BoxLayout:
                                size_hint_y: None
                                height: dp(22)
                                Label:
                                    text: "CONTACTOS DE EMERGENCIA"
                                    font_size: '11sp'
                                    bold: True
                                    color: 0.72, 0.77, 0.91, 1
                                    halign: 'left'
                                    text_size: self.size
                                Button:
                                    text: "Ver cámaras >"
                                    size_hint_x: None
                                    width: dp(100)
                                    background_normal: ''
                                    background_color: 0, 0, 0, 0
                                    color: 0.133, 0.827, 0.933, 1
                                    font_size: '12sp'
                                    bold: True
                                    on_release: app.switch_inner('cameras')

                            BoxLayout:
                                id: home_contacts_box
                                orientation: 'vertical'
                                spacing: dp(8)
                                size_hint_y: None
                                height: self.minimum_height

                # --- 04 · MIS CÁMARAS (CON IA EN VIVO) ---
                Screen:
                    name: 'cameras'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: [dp(16), dp(6), dp(16), dp(18)]
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Mis cámaras"
                                bold: True
                                font_size: '22sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            BoxLayout:
                                size_hint_y: None
                                height: dp(36)
                                spacing: dp(8)
                                PinkPillBtn:
                                    text: app.cam_filter_all_txt
                                    height: dp(34)
                                    font_size: '11.5sp'
                                    btn_rgba: (0.882, 0.086, 0.349, 1) if app.cam_filter == 'all' else (0.110, 0.165, 0.424, 1)
                                    on_release: app.set_cam_filter('all')
                                PinkPillBtn:
                                    text: app.cam_filter_online_txt
                                    height: dp(34)
                                    font_size: '11.5sp'
                                    btn_rgba: (0.882, 0.086, 0.349, 1) if app.cam_filter == 'online' else (0.110, 0.165, 0.424, 1)
                                    on_release: app.set_cam_filter('online')
                                PinkPillBtn:
                                    text: app.cam_filter_offline_txt
                                    height: dp(34)
                                    font_size: '11.5sp'
                                    btn_rgba: (0.882, 0.086, 0.349, 1) if app.cam_filter == 'offline' else (0.110, 0.165, 0.424, 1)
                                    on_release: app.set_cam_filter('offline')

                            # Stream IA en vivo (OpenCV + MediaPipe)
                            SosCard:
                                padding: dp(12)
                                spacing: dp(8)
                                Label:
                                    text: "EN VIVO · " + app.active_camera_name + " (" + app.fps_text + ")"
                                    bold: True
                                    font_size: '12sp'
                                    color: 0.133, 0.827, 0.933, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(20)
                                Image:
                                    id: cam_live_img
                                    size_hint_y: None
                                    height: dp(180)
                                    fit_mode: 'contain'
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(20)
                                    Label:
                                        text: app.brusquedad_label
                                        bold: True
                                        font_size: '12sp'
                                        color: (0.902, 0.110, 0.271, 1) if app.threat_detected else (1, 1, 1, 1)
                                        halign: 'left'
                                        text_size: self.size
                                    Label:
                                        text: app.action_class_text
                                        bold: True
                                        font_size: '11sp'
                                        color: (0.902, 0.110, 0.271, 1) if app.action_class_text == 'ATAQUE' else ((0.063, 0.725, 0.506, 1) if app.action_class_text == 'SALUDO' else (0.133, 0.827, 0.933, 1))
                                        size_hint_x: None
                                        width: dp(72)
                                        halign: 'right'
                                        text_size: self.size
                                BrusquedadBar:
                                    pct: app.brusquedad_pct
                                    threshold: app.brusquedad_threshold
                                    is_threat: app.threat_detected
                                Label:
                                    text: app.ai_status_text
                                    font_size: '12sp'
                                    color: 0.72, 0.77, 0.91, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(18)
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(38)
                                    spacing: dp(8)
                                    PinkPillBtn:
                                        text: "Apagar cam" if app.camera_enabled else "Encender cam"
                                        height: dp(36)
                                        font_size: '11.5sp'
                                        btn_rgba: 0.114, 0.455, 0.847, 1
                                        on_release: app.toggle_camera()
                                    PinkPillBtn:
                                        text: "Detener IA" if app.threat_detection_enabled else "Activar IA"
                                        height: dp(36)
                                        font_size: '11.5sp'
                                        on_release: app.toggle_detection()
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(36)
                                    spacing: dp(8)
                                    PinkPillBtn:
                                        text: "Integrada (0)"
                                        height: dp(34)
                                        font_size: '11sp'
                                        btn_rgba: 0.357, 0.090, 0.608, 1
                                        on_release: app.quick_switch_camera('0', 'Cámara integrada (0)', 'integrada')
                                    PinkPillBtn:
                                        text: "USB Externa (1)"
                                        height: dp(34)
                                        font_size: '11sp'
                                        btn_rgba: 0.114, 0.455, 0.847, 1
                                        on_release: app.quick_switch_camera('1', 'Cámara externa USB (1)', 'externa')

                            BoxLayout:
                                id: cameras_list_box
                                orientation: 'vertical'
                                spacing: dp(10)
                                size_hint_y: None
                                height: self.minimum_height

                            PinkPillBtn:
                                text: "+ Añadir cámara"
                                on_release: app.open_add_camera_dialog()

                # --- 05 · MI PERFIL ---
                Screen:
                    name: 'profile'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: dp(16)
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Mi perfil"
                                bold: True
                                font_size: '22sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            SosCard:
                                Label:
                                    text: app.user_name
                                    bold: True
                                    font_size: '18sp'
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(24)
                                Label:
                                    text: "Teléfono: " + app.user_phone
                                    font_size: '13sp'
                                    color: 0.72, 0.77, 0.91, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(20)
                                Label:
                                    text: "Código postal: " + app.user_postal
                                    font_size: '13sp'
                                    color: 0.72, 0.77, 0.91, 1
                                    halign: 'left'
                                    text_size: self.size
                                    size_hint_y: None
                                    height: dp(20)
                                PinkPillBtn:
                                    text: "Editar perfil"
                                    on_release: app.open_edit_profile_dialog()

                            SosCard:
                                PinkPillBtn:
                                    text: "Contactos configurados"
                                    btn_rgba: 0.114, 0.455, 0.847, 1
                                    on_release: app.switch_inner('contacts')
                                PinkPillBtn:
                                    text: "Actualizar mi PIN de 4 dígitos"
                                    btn_rgba: 0.357, 0.090, 0.608, 1
                                    on_release: app.open_change_pin_dialog()
                                PinkPillBtn:
                                    text: "Controla quién puede ver tu ubicación"
                                    btn_rgba: 0.114, 0.455, 0.847, 1
                                    on_release: app.open_privacy_dialog()

                # --- 06 · CONTACTOS DE EMERGENCIA ---
                Screen:
                    name: 'contacts'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: dp(16)
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Contactos de emergencia"
                                bold: True
                                font_size: '21sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            BoxLayout:
                                id: contacts_full_box
                                orientation: 'vertical'
                                spacing: dp(10)
                                size_hint_y: None
                                height: self.minimum_height

                            PinkPillBtn:
                                text: "+ Añadir contacto"
                                on_release: app.open_add_contact_dialog()

                # --- 07 · AJUSTES ---
                Screen:
                    name: 'settings'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: dp(16)
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Ajustes"
                                bold: True
                                font_size: '22sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            Label:
                                text: "PREFERENCIAS"
                                font_size: '11sp'
                                bold: True
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(18)

                            SosCard:
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(34)
                                    Label:
                                        text: "Notificaciones"
                                        halign: 'left'
                                        text_size: self.size
                                    CyanSwitchBtn:
                                        is_on: app.pref_notifications
                                        on_release: app.pref_notifications = not app.pref_notifications
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(34)
                                    Label:
                                        text: "Sonido de alarma"
                                        halign: 'left'
                                        text_size: self.size
                                    CyanSwitchBtn:
                                        is_on: app.pref_alarm_sound
                                        on_release: app.pref_alarm_sound = not app.pref_alarm_sound
                                BoxLayout:
                                    size_hint_y: None
                                    height: dp(34)
                                    Label:
                                        text: "Modo silencioso"
                                        halign: 'left'
                                        text_size: self.size
                                    CyanSwitchBtn:
                                        is_on: app.pref_silent_mode
                                        on_release: app.pref_silent_mode = not app.pref_silent_mode

                            Label:
                                text: "SEGURIDAD Y SOPORTE"
                                font_size: '11sp'
                                bold: True
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(18)

                            SosCard:
                                PinkPillBtn:
                                    text: "Cambiar PIN de seguridad"
                                    btn_rgba: 0.357, 0.090, 0.608, 1
                                    on_release: app.open_change_pin_dialog()
                                PinkPillBtn:
                                    text: "Privacidad y permisos"
                                    btn_rgba: 0.114, 0.455, 0.847, 1
                                    on_release: app.open_privacy_dialog()
                                PinkPillBtn:
                                    text: "Dispositivos conectados"
                                    btn_rgba: 0.114, 0.455, 0.847, 1
                                    on_release: app.switch_inner('cameras')
                                PinkPillBtn:
                                    text: "Centro de ayuda"
                                    btn_rgba: 0.110, 0.165, 0.424, 1
                                    on_release: app.show_toast("Soporte SEGURIDAD SOS: soporte@vigia.local")
                                PinkPillBtn:
                                    text: "Términos y privacidad"
                                    btn_rgba: 0.110, 0.165, 0.424, 1
                                    on_release: app.switch_inner('terms')
                                PinkPillBtn:
                                    text: "Flujo de permisos (Pasos 1–3)"
                                    btn_rgba: 0.110, 0.165, 0.424, 1
                                    on_release: app.goto_root('permissions')

                # --- 09 · ALERTA SOS (PANTALLA DEDICADA) ---
                Screen:
                    name: 'sos'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: dp(16)
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Alerta SOS"
                                bold: True
                                font_size: '22sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            SosCard:
                                card_rgba: 0.357, 0.090, 0.608, 1
                                border_rgba: 0.55, 0.30, 0.85, 0.5
                                padding: dp(16)
                                spacing: dp(10)
                                FloatLayout:
                                    size_hint_y: None
                                    height: dp(156)
                                    Widget:
                                        size_hint: None, None
                                        size: dp(150), dp(150)
                                        pos_hint: {'center_x': 0.5, 'center_y': 0.5}
                                        canvas:
                                            Color:
                                                rgba: 1, 1, 1, 0.25
                                            Line:
                                                circle: (self.center_x, self.center_y, dp(70))
                                                width: dp(3)
                                            Color:
                                                rgba: 0.133, 0.827, 0.933, 1
                                            Line:
                                                circle: (self.center_x, self.center_y, dp(70), 0, app.sos_progress * 360)
                                                width: dp(4)
                                    Button:
                                        text: "SOS"
                                        bold: True
                                        font_size: '26sp'
                                        size_hint: None, None
                                        size: dp(126), dp(126)
                                        pos_hint: {'center_x': 0.5, 'center_y': 0.5}
                                        background_normal: ''
                                        background_down: ''
                                        background_color: 0, 0, 0, 0
                                        color: 1, 1, 1, 1
                                        on_press: app.start_sos_hold()
                                        on_release: app.cancel_sos_hold()
                                        canvas.before:
                                            Color:
                                                rgba: 0.902, 0.110, 0.271, 1
                                            Ellipse:
                                                pos: self.pos
                                                size: self.size
                                Label:
                                    text: app.sos_hold_text
                                    font_size: '12.5sp'
                                    color: 0.88, 0.84, 1, 1
                                    size_hint_y: None
                                    height: dp(18)
                                PinkPillBtn:
                                    text: "ENVIAR ALERTA SOS INMEDIATA"
                                    height: dp(48)
                                    btn_rgba: 0.902, 0.110, 0.271, 1
                                    on_release: app.trigger_sos_alert()
                                Label:
                                    text: "Registra el incidente en PostgreSQL (incidents + notifications)."
                                    font_size: '11.5sp'
                                    color: 0.88, 0.84, 1, 1
                                    halign: 'center'
                                    text_size: (self.width, None)
                                    size_hint_y: None
                                    height: self.texture_size[1] + dp(4)

                            Label:
                                text: "HISTORIAL RECIENTE (INCIDENTS)"
                                font_size: '11sp'
                                bold: True
                                color: 0.72, 0.77, 0.91, 1
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(18)

                            BoxLayout:
                                id: sos_alerts_box
                                orientation: 'vertical'
                                spacing: dp(8)
                                size_hint_y: None
                                height: self.minimum_height

                # --- 10 · TÉRMINOS Y CONDICIONES ---
                Screen:
                    name: 'terms'
                    SmoothScrollView:
                        BoxLayout:
                            orientation: 'vertical'
                            padding: dp(16)
                            spacing: dp(12)
                            size_hint_y: None
                            height: self.minimum_height

                            Label:
                                text: "Términos y condiciones"
                                bold: True
                                font_size: '21sp'
                                halign: 'left'
                                text_size: self.size
                                size_hint_y: None
                                height: dp(28)

                            SosCard:
                                Label:
                                    text: app.terms_title
                                    bold: True
                                    font_size: '14.5sp'
                                    color: 1, 1, 1, 1
                                    halign: 'left'
                                    valign: 'top'
                                    text_size: (self.width, None)
                                    size_hint_y: None
                                    height: self.texture_size[1] + dp(4)
                                Label:
                                    text: app.terms_subtitle
                                    bold: True
                                    font_size: '11.5sp'
                                    color: 0.133, 0.827, 0.933, 1
                                    halign: 'left'
                                    valign: 'top'
                                    text_size: (self.width, None)
                                    size_hint_y: None
                                    height: self.texture_size[1] + dp(4)
                                Label:
                                    text: app.terms_content
                                    font_size: '12.5sp'
                                    color: 0.82, 0.86, 0.96, 1
                                    halign: 'left'
                                    valign: 'top'
                                    text_size: (self.width, None)
                                    size_hint_y: None
                                    height: self.texture_size[1] + dp(12)
                                PinkPillBtn:
                                    text: "Aceptar"
                                    on_release: app.accept_terms()

            # Toast sutil
            Label:
                text: app.toast_text
                size_hint_y: None
                height: dp(24) if app.toast_text else 0
                opacity: 1 if app.toast_text else 0
                font_size: '11.5sp'
                color: 0.133, 0.827, 0.933, 1

            # 11 · Barra de navegación inferior redondeada (3 pestañas: INICIO, ALERTA SOS, AJUSTES)
            BoxLayout:
                size_hint_y: None
                height: dp(66)
                padding: [dp(12), dp(6), dp(12), dp(8)]
                BoxLayout:
                    padding: [dp(4), 0]
                    canvas.before:
                        Color:
                            rgba: 0.110, 0.165, 0.424, 1
                        RoundedRectangle:
                            pos: self.pos
                            size: self.size
                            radius: [dp(24)]
                        Color:
                            rgba: 0.204, 0.278, 0.600, 1
                        Line:
                            rounded_rectangle: (self.x, self.y, self.width, self.height, dp(24))
                            width: 1

                    BottomNavTab:
                        text: "INICIO"
                        is_active: app.active_screen == 'home'
                        on_release: app.switch_inner('home')
                    BottomNavTab:
                        text: "ALERTA SOS"
                        is_active: app.active_screen == 'sos'
                        on_release: app.switch_inner('sos')
                    BottomNavTab:
                        text: "AJUSTES"
                        is_active: app.active_screen == 'settings'
                        on_release: app.switch_inner('settings')

        # 11 · Menú lateral (Drawer overlay)
        FloatLayout:
            id: drawer_overlay
            size_hint: (1, 1) if app.drawer_open else (0, 0)
            opacity: 1 if app.drawer_open else 0
            disabled: not app.drawer_open
            canvas.before:
                Color:
                    rgba: 0.02, 0.04, 0.14, 0.72
                Rectangle:
                    pos: self.pos
                    size: self.size

            Button:
                size_hint: 1, 1
                background_normal: ''
                background_color: 0, 0, 0, 0
                on_release: app.toggle_drawer(False)

            BoxLayout:
                orientation: 'vertical'
                size_hint: None, 1
                width: dp(276)
                pos_hint: {'x': 0, 'y': 0}
                padding: [dp(16), dp(22), dp(16), dp(18)]
                spacing: dp(8)
                canvas.before:
                    Color:
                        rgba: 0.051, 0.082, 0.263, 1
                    Rectangle:
                        pos: self.pos
                        size: self.size
                    Color:
                        rgba: 0.204, 0.278, 0.600, 1
                    Line:
                        points: [self.right, self.y, self.right, self.top]
                        width: 1.2

                BoxLayout:
                    size_hint_y: None
                    height: dp(40)
                    spacing: dp(10)
                    HexLogo:
                        pos_hint: {'center_y': 0.5}
                    Label:
                        text: "SEGURIDAD SOS"
                        bold: True
                        font_size: '15sp'
                        halign: 'left'
                        text_size: self.size

                PinkPillBtn:
                    text: "Inicio"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'home' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('home')
                PinkPillBtn:
                    text: "Alerta SOS"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'sos' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('sos')
                PinkPillBtn:
                    text: "Mis cámaras"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'cameras' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('cameras')
                PinkPillBtn:
                    text: "Mi perfil"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'profile' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('profile')
                PinkPillBtn:
                    text: "Contactos de emergencia"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'contacts' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('contacts')
                PinkPillBtn:
                    text: "Ajustes"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'settings' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('settings')
                PinkPillBtn:
                    text: "Términos y condiciones"
                    height: dp(40)
                    btn_rgba: (0.357, 0.090, 0.608, 1) if app.active_screen == 'terms' else (0.110, 0.165, 0.424, 1)
                    on_release: app.drawer_goto('terms')

                Widget:

                PinkPillBtn:
                    text: "Cerrar sesión"
                    height: dp(42)
                    btn_rgba: 0.882, 0.086, 0.349, 1
                    on_release: app.toggle_drawer(False); app.open_logout_dialog()
"""


class AuthScreen(Screen):
    pass


class RecoverScreen(Screen):
    pass


class PermissionsScreen(Screen):
    pass


class MainAppScreen(Screen):
    pass


def make_rounded_card(orientation="vertical", padding=14, spacing=8, height=None, bg=C_CARD):
    box = BoxLayout(orientation=orientation, padding=dp(padding), spacing=dp(spacing))
    if height is not None:
        box.size_hint_y = None
        box.height = dp(height)
    with box.canvas.before:
        Color(*bg)
        rect = RoundedRectangle(pos=box.pos, size=box.size, radius=[dp(18)])
        Color(*C_BORDER)
        border = Line(rounded_rectangle=(box.x, box.y, box.width, box.height, dp(18)), width=1.1)

    def _sync(*_args):
        rect.pos = box.pos
        rect.size = box.size
        border.rounded_rectangle = (box.x, box.y, box.width, box.height, dp(18))

    box.bind(pos=_sync, size=_sync)
    return box


def make_pill_button(text, bg=C_PINK, height=44, on_release=None):
    btn = Button(
        text=text,
        bold=True,
        font_size="13sp",
        color=C_WHITE,
        background_normal="",
        background_down="",
        background_color=(0, 0, 0, 0),
        size_hint_y=None,
        height=dp(height),
    )
    with btn.canvas.before:
        Color(*bg)
        rect = RoundedRectangle(pos=btn.pos, size=btn.size, radius=[dp(height / 2)])
    btn.bind(pos=lambda *_: setattr(rect, "pos", btn.pos), size=lambda *_: setattr(rect, "size", btn.size))
    if on_release:
        btn.bind(on_release=on_release)
    return btn


def make_dialog_input(hint="", text="", password=False):
    return TextInput(
        text=text,
        hint_text=hint,
        password=password,
        multiline=False,
        size_hint_y=None,
        height=dp(42),
        padding=[dp(12), dp(10)],
        background_normal="",
        background_active="",
        background_color=C_NAVY,
        foreground_color=C_WHITE,
        hint_text_color=C_MUTED,
        cursor_color=C_CYAN,
        font_size="13sp",
    )


class SeguridadSOSApp(App):
    """App móvil 100% Kivy puro con el sistema de diseño SEGURIDAD SOS."""

    auth_tab = StringProperty("login")
    remember_me = BooleanProperty(True)
    terms_accepted = BooleanProperty(False)
    active_screen = StringProperty("home")
    drawer_open = BooleanProperty(False)
    toast_text = StringProperty("")

    # Usuario (sin datos demo quemados; cargado 100% real desde PostgreSQL)
    user_id = NumericProperty(0)
    user_name = StringProperty("")
    first_name = StringProperty("")
    user_phone = StringProperty("")
    user_postal = StringProperty("170150")

    # SOS pulsado 3s
    sos_progress = NumericProperty(0.0)
    sos_hold_text = StringProperty("Mantén pulsado 3 segundos")

    # Cámaras e IA + Medidor de Brusquedad + Sensores + Alarma
    cam_filter = StringProperty("all")
    cam_filter_all_txt = StringProperty("Todas (0)")
    cam_filter_online_txt = StringProperty("En línea (0)")
    cam_filter_offline_txt = StringProperty("Sin conexión (0)")
    active_camera_name = StringProperty("Cámara integrada (0)")
    fps_text = StringProperty("0 FPS")
    camera_enabled = BooleanProperty(True)
    camera_connected = BooleanProperty(False)
    threat_detection_enabled = BooleanProperty(True)
    threat_detected = BooleanProperty(False)
    alarm_reason = StringProperty("Movimiento violento sostenido detectado")
    ai_status_text = StringProperty("Detección biomecánica y temporal activa")
    brusquedad_pct = NumericProperty(0)
    brusquedad_threshold = NumericProperty(65)
    brusquedad_label = StringProperty("Brusquedad: 0% | Umbral: 65%")
    action_class_text = StringProperty("NORMAL")
    sensor_cam_txt = StringProperty("CONECTANDO")
    sensor_gps_txt = StringProperty("INACTIVO")
    sensor_audio_txt = StringProperty("LISTO")
    gps_active = BooleanProperty(False)
    audio_active = BooleanProperty(False)
    location_text = StringProperty("Ubicación en espera · presiona Compartir ubicación")

    # Preferencias (07 · Ajustes)
    pref_notifications = BooleanProperty(True)
    pref_alarm_sound = BooleanProperty(True)
    pref_silent_mode = BooleanProperty(False)

    # Términos (10 + Modal)
    terms_id = NumericProperty(1)
    terms_title = StringProperty("Términos y Condiciones")
    terms_subtitle = StringProperty("Versión móvil · Última actualización: 30/11/2026")
    terms_content = StringProperty(DEFAULT_TERMS_CONTENT)

    # Flujo de permisos (14, 15, 16)
    perm_step = NumericProperty(1)
    perm_step_label = StringProperty("Paso 1 de 3")
    perm_title = StringProperty("Permitir acceso a la cámara")
    perm_desc = StringProperty("Usamos la cámara para detección en tiempo real con OpenCV y MediaPipe.")
    perm_cta = StringProperty("Permitir cámara")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._sos_event = None
        self._sos_elapsed = 0.0
        self._poll_ev = None
        self._vision_ev = None
        self._snap_ev = None
        self._snap_busy = False
        self._siren_stop = threading.Event()
        self._siren_thread = None
        self._cameras_cache = []
        self._perm_states = {"camera": False, "microphone": False, "location": False}

    def build(self):
        self.title = "SEGURIDAD SOS — Tu tranquilidad empieza aquí"
        return Builder.load_string(KV)

    def on_start(self):
        self._restore_session()
        self.fetch_terms()
        self.refresh_backend()
        self._vision_ev = Clock.schedule_interval(lambda dt: self.fetch_vision_status(), 1.2)
        self._poll_ev = Clock.schedule_interval(lambda dt: self.refresh_backend(), 4.0)
        self._snap_ev = Clock.schedule_interval(lambda dt: self.fetch_snapshot(), 0.7)

    def _save_session(self):
        if not self.remember_me:
            self._clear_session()
            return
        try:
            SESSION_FILE.write_text(
                json.dumps({
                    "user_id": int(self.user_id),
                    "user_name": self.user_name,
                    "user_phone": self.user_phone,
                    "user_postal": self.user_postal,
                }),
                encoding="utf-8",
            )
        except Exception:
            pass

    def _clear_session(self):
        try:
            if SESSION_FILE.exists():
                SESSION_FILE.unlink()
        except Exception:
            pass

    def _restore_session(self):
        """Solo restaura sesión si existe una cuenta REAL (user_id > 0) verificada en PostgreSQL."""
        try:
            if not SESSION_FILE.is_file():
                return
            data = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            uid = int(data.get("user_id") or 0)
            if uid <= 0:
                self._clear_session()
                return
            saved_postal = data.get("user_postal") or "170150"

            def worker():
                try:
                    resp = requests.get(f"{API_BASE_URL}/api/user/{uid}", timeout=2.5)
                    if resp.ok:
                        payload = resp.json()
                        user = payload.get("user") if payload.get("success") else None
                        if user and int(user.get("id") or 0) > 0:
                            def _enter(_dt):
                                self.user_id = int(user["id"])
                                self.user_name = user.get("name") or ""
                                self.first_name = (self.user_name.split()[0] if self.user_name else "Usuario")
                                self.user_phone = user.get("phone") or ""
                                self.user_postal = saved_postal
                                self.root.current = "main"
                                self.switch_inner("home")
                                self.refresh_backend()
                            Clock.schedule_once(_enter)
                            return
                    # Si el usuario no existe (ej. tabla users vacía), limpiar sesión guardada
                    Clock.schedule_once(lambda _dt: self._clear_session())
                except Exception:
                    pass

            threading.Thread(target=worker, daemon=True).start()
        except Exception:
            self._clear_session()

    def _post_async(self, path: str, payload: dict, on_done=None):
        def worker():
            try:
                requests.post(f"{API_BASE_URL}{path}", json=payload, timeout=3.0)
            except Exception:
                pass
            if on_done:
                Clock.schedule_once(lambda dt: on_done(), 0.2)

        threading.Thread(target=worker, daemon=True).start()

    def quick_switch_camera(self, source: str, name: str, camera_type: str):
        self._post_async(
            "/api/cameras/switch",
            {"source": source, "name": name, "camera_type": camera_type, "save": True},
            on_done=self.fetch_cameras,
        )
        self.show_toast(f"Cambiando a {name}...")

    def on_stop(self):
        self._stop_siren_audio()
        if self._vision_ev:
            self._vision_ev.cancel()
        if self._poll_ev:
            self._poll_ev.cancel()
        if self._snap_ev:
            self._snap_ev.cancel()

    # ------------------------------------------------------------ sirena sonora
    def _start_siren_audio(self):
        if not self.pref_alarm_sound or self.pref_silent_mode:
            return
        if self._siren_thread and self._siren_thread.is_alive():
            return
        self._siren_stop.clear()

        def worker():
            high = True
            while not self._siren_stop.is_set() and self.threat_detected:
                if not self.pref_alarm_sound or self.pref_silent_mode:
                    break
                if winsound is not None:
                    try:
                        winsound.Beep(1180 if high else 840, 220)
                    except Exception:
                        time.sleep(0.25)
                else:
                    time.sleep(0.25)
                high = not high
                self._siren_stop.wait(0.12)

        self._siren_thread = threading.Thread(target=worker, daemon=True)
        self._siren_thread.start()

    def _stop_siren_audio(self):
        self._siren_stop.set()

    def silence_alarm(self):
        self._stop_siren_audio()
        self.threat_detected = False
        self.alarm_reason = ""
        self._post_async("/api/detection/silence", {}, on_done=self.fetch_vision_status)
        self.show_toast("Alarma silenciada.")

    # ------------------------------------------------------------- navegación
    def show_toast(self, msg: str):
        self.toast_text = msg
        Clock.schedule_once(lambda dt: setattr(self, "toast_text", ""), 3.0)

    def goto_root(self, screen_name: str):
        self.root.current = screen_name

    def toggle_drawer(self, state: bool):
        self.drawer_open = bool(state)

    def switch_inner(self, screen_name: str):
        self.active_screen = screen_name
        main_scr = self.root.get_screen("main")
        main_scr.ids.inner_sm.current = screen_name
        if screen_name == "cameras":
            self.fetch_cameras()
        elif screen_name in ("home", "contacts"):
            self.fetch_contacts()
        elif screen_name == "sos":
            self.fetch_alerts()
        elif screen_name == "terms":
            self.fetch_terms()

    def drawer_goto(self, screen_name: str):
        self.toggle_drawer(False)
        self.switch_inner(screen_name)

    def set_auth_tab(self, tab_name: str):
        self.auth_tab = tab_name
        try:
            auth_scr = self.root.get_screen("auth")
            if "auth_sm" in auth_scr.ids:
                auth_scr.ids.auth_sm.current = tab_name
        except Exception:
            pass

    def open_terms_from_auth(self):
        self.open_terms_viewer_dialog()

    # --------------------------------------------------------------- auth 01/02/08
    def do_login(self, phone: str, pin: str):
        phone = (phone or "").strip()
        pin = (pin or "").strip()
        if not phone or not pin:
            self.show_toast("Ingresa tu teléfono móvil y PIN de 4 dígitos.")
            return

        def worker():
            try:
                resp = requests.post(
                    f"{API_BASE_URL}/api/login",
                    json={"phone": phone, "pin": pin},
                    timeout=3.0,
                )
                data = resp.json()
                Clock.schedule_once(lambda dt: self._on_auth_ok(resp.ok, data, False))
            except Exception:
                Clock.schedule_once(lambda dt: self.show_toast("Inicia run_api.bat para conectar con localhost:5000"))

        threading.Thread(target=worker, daemon=True).start()

    def do_register(self, name: str, phone: str, postal: str, pin: str):
        if not self.terms_accepted:
            self.open_terms_required_dialog()
            return
        name = (name or "").strip()
        phone = (phone or "").strip()
        pin = (pin or "").strip()
        if not name or not phone or not pin:
            self.show_toast("Completa nombre, teléfono y PIN de 4 dígitos.")
            return
        self.user_postal = (postal or "170150").strip()

        def worker():
            try:
                resp = requests.post(
                    f"{API_BASE_URL}/api/register",
                    json={"name": name, "phone": phone, "pin": pin},
                    timeout=3.0,
                )
                data = resp.json()
                Clock.schedule_once(lambda dt: self._on_auth_ok(resp.ok, data, True))
            except Exception:
                Clock.schedule_once(lambda dt: self.show_toast("Sin conexión con localhost:5000"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_auth_ok(self, ok: bool, data: dict, is_register: bool):
        if not ok or not data.get("success"):
            self.show_toast(data.get("message", "No se pudo autenticar."))
            return
        user = data.get("user") or {}
        uid = int(user.get("id") or 0)
        if uid <= 0:
            self.show_toast("Cuenta no válida en PostgreSQL.")
            return
        self.user_id = uid
        self.user_name = (user.get("name") or "").strip()
        self.first_name = self.user_name.split()[0] if self.user_name else "Usuario"
        self.user_phone = (user.get("phone") or "").strip()
        self._save_session()
        if is_register:
            self.perm_step = 1
            self._sync_perm_ui()
            self.goto_root("permissions")
        else:
            self.goto_root("main")
            self.switch_inner("home")
        self.refresh_backend()

    def fill_demo_otp(self):
        rec = self.root.get_screen("recover")
        for idx, digit in enumerate("123456", start=1):
            rec.ids[f"otp_{idx}"].text = digit
        self.show_toast("Código de 6 dígitos enviado.")

    def do_recover_pin(self, phone: str, new_pin: str):
        phone = (phone or "").strip()
        new_pin = (new_pin or "").strip()
        if not phone or len(new_pin) < 4:
            self.show_toast("Ingresa teléfono y nuevo PIN de 4 dígitos.")
            return

        def worker():
            try:
                requests.post(
                    f"{API_BASE_URL}/api/recover/pin",
                    json={"phone": phone, "new_pin": new_pin},
                    timeout=3.0,
                )
            except Exception:
                pass
            Clock.schedule_once(lambda dt: (self.goto_root("auth"), self.open_saved_dialog()))

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------ permisos 14-16
    def _sync_perm_ui(self):
        steps = {
            1: ("Paso 1 de 3", "Permitir acceso a la cámara", "Usamos la cámara para monitoreo IA con OpenCV y MediaPipe.", "Permitir cámara"),
            2: ("Paso 2 de 3", "Permitir acceso al micrófono", "Mide el nivel de audio ambiental en situaciones de riesgo.", "Permitir micrófono"),
            3: ("Paso 3 de 3", "Permitir ubicación GPS", "Envía tu ubicación a contactos de emergencia en alertas SOS.", "Permitir ubicación"),
        }
        lbl, title, desc, cta = steps[int(self.perm_step)]
        self.perm_step_label = lbl
        self.perm_title = title
        self.perm_desc = desc
        self.perm_cta = cta

    def allow_current_permission(self):
        key = {1: "camera", 2: "microphone", 3: "location"}[int(self.perm_step)]
        self._perm_states[key] = True
        self.next_permission_step()

    def next_permission_step(self):
        if self.perm_step < 3:
            self.perm_step += 1
            self._sync_perm_ui()
        else:
            self.perm_step = 1
            self._sync_perm_ui()
            self.goto_root("main")
            self.switch_inner("home")
            self.open_saved_dialog()

    # ---------------------------------------------------------------- SOS 3s
    def start_sos_hold(self):
        self.cancel_sos_hold()
        self._sos_elapsed = 0.0
        self.sos_hold_text = "Enviando alerta en 3s..."
        self._sos_event = Clock.schedule_interval(self._tick_sos, 0.05)

    def _tick_sos(self, dt):
        self._sos_elapsed += dt
        self.sos_progress = min(self._sos_elapsed / 3.0, 1.0)
        left = max(1, int(3 - self._sos_elapsed) + 1)
        self.sos_hold_text = f"Enviando alerta en {left}s..."
        if self._sos_elapsed >= 3.0:
            self.cancel_sos_hold()
            self.trigger_sos_alert()

    def cancel_sos_hold(self):
        if self._sos_event:
            self._sos_event.cancel()
            self._sos_event = None
        self._sos_elapsed = 0.0
        self.sos_progress = 0.0
        self.sos_hold_text = "Mantén pulsado 3 segundos"

    def trigger_sos_alert(self):
        def worker():
            msg = "Alerta SOS registrada en incidents y notificada a tus contactos."
            try:
                resp = requests.post(
                    f"{API_BASE_URL}/api/sos",
                    json={"user_id": self.user_id or None, "source": "mobile_seguridad_sos"},
                    timeout=3.0,
                )
                if resp.ok:
                    msg = resp.json().get("message", msg)
            except Exception:
                pass
            Clock.schedule_once(lambda dt: (self.open_sos_sent_dialog(msg), self.fetch_alerts()))

        threading.Thread(target=worker, daemon=True).start()

    def share_location_action(self):
        self._perm_states["location"] = True
        self.gps_active = True
        self.sensor_gps_txt = "ACTIVO"
        addr = f"Quito ({self.user_postal}) · Ubicación compartida en vivo"
        self.location_text = addr
        self._post_async(
            "/api/location",
            {"active": True, "address": addr, "latitude": -0.1807, "longitude": -78.4678},
        )
        self.open_saved_dialog()

    # ------------------------------------------------------------ API sync
    def refresh_backend(self):
        self.fetch_vision_status()
        self.fetch_global_status()
        if self.root and self.root.current == "main":
            if self.active_screen in ("home", "contacts"):
                self.fetch_contacts()
            if self.active_screen in ("home", "cameras"):
                self.fetch_cameras()
            if self.active_screen == "sos":
                self.fetch_alerts()

    def fetch_global_status(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/status", timeout=2.2)
                if resp.ok:
                    data = resp.json()
                    Clock.schedule_once(lambda dt: self._apply_global_status(data))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _apply_global_status(self, data: dict):
        loc = data.get("location") or {}
        if loc.get("active"):
            self.gps_active = True
            self.sensor_gps_txt = "ACTIVO"
            if loc.get("address"):
                self.location_text = str(loc.get("address"))
        elif not self.gps_active:
            self.sensor_gps_txt = "INACTIVO"

    def fetch_vision_status(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/detection/status", timeout=2.2)
                if resp.ok:
                    st = resp.json()
                    Clock.schedule_once(lambda dt: self._apply_vision(st))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _apply_vision(self, st: dict):
        self.active_camera_name = st.get("camera_name") or "Cámara integrada (0)"
        self.fps_text = f"{int(st.get('fps') or 0)} FPS"
        self.camera_enabled = bool(st.get("camera_enabled", True))
        self.camera_connected = bool(st.get("camera_connected", False))
        self.threat_detection_enabled = bool(st.get("threat_detection_enabled", True))

        if not self.camera_enabled:
            self.sensor_cam_txt = "APAGADA"
        elif self.camera_connected:
            self.sensor_cam_txt = "ACTIVA"
        else:
            self.sensor_cam_txt = "CONECTANDO"

        br_pct = int(round(float(st.get("brusquedad_pct", st.get("violence_score", 0)) or 0)))
        br_thresh = int(round(float(st.get("brusquedad_threshold", 65) or 65)))
        self.brusquedad_pct = max(0, min(100, br_pct))
        self.brusquedad_threshold = br_thresh
        self.brusquedad_label = f"Brusquedad: {self.brusquedad_pct}% | Umbral: {self.brusquedad_threshold}%"
        self.action_class_text = str(st.get("action_class") or "normal").upper()

        is_threat = bool(st.get("threat_detected", False)) and self.threat_detection_enabled
        if is_threat:
            self.threat_detected = True
            self.alarm_reason = st.get("threat_reason") or f"Movimiento violento (Brusquedad {self.brusquedad_pct}%)"
            self.ai_status_text = f"¡AMENAZA! {self.alarm_reason}"
            self._start_siren_audio()
        else:
            if self.threat_detected:
                self._stop_siren_audio()
            self.threat_detected = False
            self.ai_status_text = (
                f"{st.get('status_text', 'IA activa')} · "
                f"P:{st.get('persons_detected', 0)} M:{st.get('hands_detected', 0)}"
            )

    def fetch_snapshot(self):
        if (
            self._snap_busy
            or not self.root
            or self.root.current != "main"
            or self.active_screen not in ("home", "cameras")
        ):
            return
        self._snap_busy = True

        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/snapshot", timeout=2.0)
                if resp.ok and resp.content:
                    raw = resp.content
                    Clock.schedule_once(lambda dt: self._set_cam_texture(raw))
            except Exception:
                pass
            finally:
                self._snap_busy = False

        threading.Thread(target=worker, daemon=True).start()

    def _set_cam_texture(self, raw: bytes):
        try:
            tex = CoreImage(io.BytesIO(raw), ext="jpg").texture
            ids = self.root.get_screen("main").ids
            if "cam_live_img" in ids:
                ids.cam_live_img.texture = tex
            if "home_live_img" in ids:
                ids.home_live_img.texture = tex
        except Exception:
            pass

    def toggle_camera(self):
        nxt = not self.camera_enabled
        self._post_async("/api/camera/toggle", {"enabled": nxt}, on_done=self.fetch_vision_status)
        self.camera_enabled = nxt

    def toggle_detection(self):
        nxt = not self.threat_detection_enabled
        self._post_async("/api/detection/toggle", {"enabled": nxt}, on_done=self.fetch_vision_status)
        self.threat_detection_enabled = nxt

    # ------------------------------------------------------------ cámaras 04
    def set_cam_filter(self, flt: str):
        self.cam_filter = flt
        self._render_cameras()

    def fetch_cameras(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/cameras", timeout=2.5)
                if resp.ok:
                    cams = resp.json().get("cameras", [])
                    Clock.schedule_once(lambda dt: self._set_cameras(cams))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _set_cameras(self, cams: list):
        self._cameras_cache = cams
        total = len(cams)
        online = sum(1 for c in cams if c.get("status") == "connected")
        self.cam_filter_all_txt = f"Todas ({total})"
        self.cam_filter_online_txt = f"En línea ({online})"
        self.cam_filter_offline_txt = f"Sin conexión ({total - online})"
        self._render_cameras()

    def _render_cameras(self):
        box = self.root.get_screen("main").ids.cameras_list_box
        box.clear_widgets()
        filtered = [
            c for c in self._cameras_cache
            if self.cam_filter == "all"
            or (self.cam_filter == "online" and c.get("status") == "connected")
            or (self.cam_filter == "offline" and c.get("status") != "connected")
        ]
        if not filtered:
            box.add_widget(Label(text="Sin cámaras en este filtro.", size_hint_y=None, height=dp(30), color=C_MUTED, font_size="12.5sp"))
            return

        for cam in filtered:
            is_on = cam.get("status") == "connected"
            card = make_rounded_card(orientation="vertical", padding=12, spacing=6, height=104)
            badge = Label(
                text="● En línea" if is_on else "● Sin conexión",
                bold=True,
                font_size="11.5sp",
                color=C_CYAN if is_on else C_MUTED,
                halign="left",
                size_hint_y=None,
                height=dp(18),
            )
            badge.bind(size=badge.setter("text_size"))

            row = BoxLayout(orientation="horizontal", spacing=dp(8))
            info = BoxLayout(orientation="vertical")
            n_lbl = Label(text=cam.get("name", "Cámara"), bold=True, font_size="14sp", halign="left")
            n_lbl.bind(size=n_lbl.setter("text_size"))
            s_lbl = Label(text=f"{cam.get('zone_name', 'Local')} · {str(cam.get('source', '0'))[:24]}", font_size="11sp", color=C_SOFT, halign="left")
            s_lbl.bind(size=s_lbl.setter("text_size"))
            info.add_widget(n_lbl)
            info.add_widget(s_lbl)
            row.add_widget(info)

            play_btn = make_pill_button(
                "Reproducir",
                bg=C_PINK,
                height=36,
                on_release=lambda _b, c=cam: self.open_camera_preview_dialog(c),
            )
            play_btn.size_hint_x = None
            play_btn.width = dp(104)
            row.add_widget(play_btn)

            card.add_widget(badge)
            card.add_widget(row)
            box.add_widget(card)

    # ------------------------------------------------------------ contactos & alertas & términos
    def fetch_contacts(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/contacts", timeout=2.5)
                if resp.ok:
                    items = resp.json().get("contacts", [])
                    Clock.schedule_once(lambda dt: self._render_contacts(items))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _render_contacts(self, contacts: list):
        main_ids = self.root.get_screen("main").ids
        for target_id in ("home_contacts_box", "contacts_full_box"):
            box = main_ids[target_id]
            box.clear_widgets()
            if not contacts:
                box.add_widget(Label(text="Sin contactos configurados.", size_hint_y=None, height=dp(28), color=C_MUTED, font_size="12sp"))
                continue
            for idx, c in enumerate(contacts):
                card = make_rounded_card(orientation="horizontal", padding=12, spacing=8, height=62)
                info = BoxLayout(orientation="vertical")
                l1 = Label(text=c.get("name", "Contacto"), bold=True, font_size="13.5sp", halign="left")
                l1.bind(size=l1.setter("text_size"))
                l2 = Label(text=f"{c.get('contact_type', 'Familiar')} · {c.get('phone') or 'Sin tel.'}", font_size="11.5sp", color=C_SOFT, halign="left")
                l2.bind(size=l2.setter("text_size"))
                info.add_widget(l1)
                info.add_widget(l2)
                card.add_widget(info)
                if idx == 0:
                    badge = Label(text="Principal", bold=True, font_size="11sp", color=C_CYAN, size_hint_x=None, width=dp(68))
                    card.add_widget(badge)
                box.add_widget(card)

    def fetch_alerts(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/alerts?limit=15", timeout=2.5)
                if resp.ok:
                    items = resp.json().get("alerts", [])
                    Clock.schedule_once(lambda dt: self._render_alerts(items))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _render_alerts(self, alerts: list):
        box = self.root.get_screen("main").ids.sos_alerts_box
        box.clear_widgets()
        for ev in alerts[:10]:
            card = make_rounded_card(orientation="vertical", padding=10, spacing=2, height=60)
            l1 = Label(text=ev.get("category_name") or ev.get("detection_type", "Incidente"), bold=True, font_size="13sp", color=C_CYAN, halign="left")
            l1.bind(size=l1.setter("text_size"))
            l2 = Label(text=f"{ev.get('camera_name', 'Cámara')} · {str(ev.get('detected_at', ''))[:19]}", font_size="11sp", color=C_SOFT, halign="left")
            l2.bind(size=l2.setter("text_size"))
            card.add_widget(l1)
            card.add_widget(l2)
            box.add_widget(card)

    def fetch_terms(self):
        def worker():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/terms", timeout=2.5)
                if resp.ok:
                    t = resp.json().get("terms") or {}
                    Clock.schedule_once(lambda dt: self._set_terms(t))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _set_terms(self, t: dict):
        self.terms_id = int(t.get("id") or 1)
        self.terms_title = t.get("title") or "Términos y Condiciones"
        self.terms_subtitle = t.get("subtitle") or "Versión móvil · Última actualización: 30/11/2026"
        self.terms_content = t.get("content") or DEFAULT_TERMS_CONTENT

    def accept_terms(self):
        self.terms_accepted = True
        self._post_async("/api/terms/accept", {"user_id": self.user_id or 0, "terms_id": self.terms_id})
        self.open_saved_dialog()

    def open_terms_viewer_dialog(self):
        """Modal centrado con scroll (fondo #1C2A6C) que muestra los 4 apartados legales
        y permite CERRAR o ACEPTAR (marcando el checkbox sin iniciar sesión ni enviar el formulario).
        """
        box = make_rounded_card(padding=16, spacing=10)
        mv = ModalView(
            size_hint=(0.94, 0.80),
            background="",
            background_color=(0, 0, 0, 0),
            overlay_color=(0.02, 0.04, 0.14, 0.80),
        )
        box.add_widget(self._modal_header("Términos y Condiciones", mv))

        sub_lbl = Label(
            text=self.terms_subtitle or "Versión móvil · Última actualización: 30/11/2026",
            font_size="11.5sp",
            color=C_CYAN,
            bold=True,
            halign="left",
            size_hint_y=None,
            height=dp(18),
        )
        sub_lbl.bind(size=sub_lbl.setter("text_size"))
        box.add_widget(sub_lbl)

        scroll_card = make_rounded_card(padding=10, spacing=4, bg=C_NAVY)
        sv = ScrollView(
            do_scroll_x=False,
            do_scroll_y=True,
            bar_width=dp(8),
            bar_color=C_CYAN,
            bar_inactive_color=C_BORDER,
            scroll_type=["bars", "content"],
            effect_cls=ScrollEffect,
        )
        content_box = BoxLayout(
            orientation="vertical",
            size_hint_y=None,
            padding=[dp(6), dp(6), dp(12), dp(12)],
            spacing=dp(8),
        )
        content_box.bind(minimum_height=content_box.setter("height"))

        body_lbl = Label(
            text=self.terms_content or DEFAULT_TERMS_CONTENT,
            font_size="12.5sp",
            color=C_SOFT,
            halign="left",
            valign="top",
            size_hint_y=None,
        )

        def _sync_lbl_width(*_args):
            w = max(dp(160), sv.width - dp(24))
            body_lbl.text_size = (w, None)

        def _sync_lbl_height(_inst, tex_size):
            body_lbl.height = tex_size[1] + dp(12)

        sv.bind(width=_sync_lbl_width)
        body_lbl.bind(texture_size=_sync_lbl_height)
        content_box.add_widget(body_lbl)
        sv.add_widget(content_box)
        scroll_card.add_widget(sv)
        box.add_widget(scroll_card)

        # Botones abajo a la derecha: CERRAR y ACEPTAR (#E11659)
        footer = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(10))
        footer.add_widget(Label(text=""))

        close_btn = make_pill_button("CERRAR", bg=C_BLUE, height=40, on_release=lambda *_: mv.dismiss())
        close_btn.size_hint_x = None
        close_btn.width = dp(104)

        def on_accept(*_):
            self.terms_accepted = True
            try:
                auth_scr = self.root.get_screen("auth")
                if "reg_terms_cb" in auth_scr.ids:
                    auth_scr.ids.reg_terms_cb.active = True
            except Exception:
                pass
            mv.dismiss()
            self.show_toast("Términos y Condiciones aceptados.")

        accept_btn = make_pill_button("ACEPTAR", bg=C_PINK, height=40, on_release=on_accept)
        accept_btn.size_hint_x = None
        accept_btn.width = dp(112)

        footer.add_widget(close_btn)
        footer.add_widget(accept_btn)
        box.add_widget(footer)

        mv.add_widget(box)
        mv.open()
        Clock.schedule_once(_sync_lbl_width, 0.05)

        # Refrescar en segundo plano desde /api/terms (tabla terms_and_conditions)
        def sync_terms():
            try:
                resp = requests.get(f"{API_BASE_URL}/api/terms", timeout=2.5)
                if resp.ok:
                    t = resp.json().get("terms") or {}

                    def _upd(_dt):
                        self._set_terms(t)
                        body_lbl.text = self.terms_content
                        sub_lbl.text = self.terms_subtitle
                        _sync_lbl_width()

                    Clock.schedule_once(_upd)
            except Exception:
                pass

        threading.Thread(target=sync_terms, daemon=True).start()

    # =========================================================================
    # DIÁLOGOS Y MODALES INTERACTIVOS (TODOS CON BOTÓN X DE CIERRE)
    # =========================================================================
    @staticmethod
    def _modal_header(title: str, mv: ModalView, left_action=None):
        top = BoxLayout(size_hint_y=None, height=dp(28), spacing=dp(6))
        if left_action:
            top.add_widget(left_action)
        else:
            lbl = Label(text=title, bold=True, font_size="16.5sp", halign="left", valign="middle")
            lbl.bind(size=lbl.setter("text_size"))
            top.add_widget(lbl)
        x_btn = Button(
            text="X",
            size_hint_x=None,
            width=dp(32),
            background_normal="",
            background_color=(0, 0, 0, 0),
            color=C_CYAN,
            bold=True,
            font_size="14sp",
        )
        x_btn.bind(on_release=lambda *_: mv.dismiss())
        top.add_widget(x_btn)
        return top

    def open_saved_dialog(self):
        box = make_rounded_card(padding=18, spacing=10)
        mv = ModalView(size_hint=(0.90, None), height=dp(240), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        close_btn = Button(text="CERRAR", size_hint_x=None, width=dp(74), background_normal="", background_color=(0, 0, 0, 0), color=C_CYAN, bold=True, font_size="11.5sp")
        close_btn.bind(on_release=lambda *_: mv.dismiss())
        top = BoxLayout(size_hint_y=None, height=dp(28))
        top.add_widget(close_btn)
        top.add_widget(Label(text=""))
        x_btn = Button(text="X", size_hint_x=None, width=dp(32), background_normal="", background_color=(0, 0, 0, 0), color=C_CYAN, bold=True)
        x_btn.bind(on_release=lambda *_: mv.dismiss())
        top.add_widget(x_btn)
        box.add_widget(top)
        box.add_widget(Label(text="Cambios guardados", bold=True, font_size="18sp", size_hint_y=None, height=dp(26)))
        msg = Label(text="Los cambios se aplicaron correctamente en SEGURIDAD SOS.", font_size="13sp", color=C_SOFT, halign="center")
        msg.bind(size=msg.setter("text_size"))
        box.add_widget(msg)
        box.add_widget(make_pill_button("ENTENDIDO", bg=C_PINK, on_release=lambda *_: mv.dismiss()))
        mv.add_widget(box)
        mv.open()

    def open_sos_sent_dialog(self, message: str):
        box = make_rounded_card(padding=18, spacing=10)
        mv = ModalView(size_hint=(0.90, None), height=dp(250), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("SOS Enviado", mv))
        lbl = Label(text=message, font_size="13sp", color=C_SOFT, halign="center")
        lbl.bind(size=lbl.setter("text_size"))
        box.add_widget(lbl)
        box.add_widget(make_pill_button("ENTENDIDO", bg=C_PINK, on_release=lambda *_: mv.dismiss()))
        mv.add_widget(box)
        mv.open()

    def open_terms_required_dialog(self):
        box = make_rounded_card(padding=18, spacing=10)
        mv = ModalView(size_hint=(0.92, None), height=dp(250), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("Acepta los términos", mv))
        lbl = Label(text="Debes aceptar los Términos y condiciones para continuar con tu registro.", font_size="12.5sp", color=C_SOFT, halign="center")
        lbl.bind(size=lbl.setter("text_size"))
        box.add_widget(lbl)
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        row.add_widget(make_pill_button("Revisar términos", bg=C_BLUE, on_release=lambda *_: (mv.dismiss(), self.open_terms_viewer_dialog())))
        row.add_widget(make_pill_button("Volver al registro", bg=C_PINK, on_release=lambda *_: mv.dismiss()))
        box.add_widget(row)
        mv.add_widget(box)
        mv.open()

    def open_logout_dialog(self):
        box = make_rounded_card(padding=18, spacing=12)
        mv = ModalView(size_hint=(0.90, None), height=dp(240), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("¿Cerrar sesión?", mv))
        box.add_widget(Label(text="Volverás a la pantalla de inicio de sesión.", font_size="13sp", color=C_SOFT))
        row = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(10))
        row.add_widget(make_pill_button("Cancelar", bg=C_BLUE, on_release=lambda *_: mv.dismiss()))
        def _do_logout(*_):
            mv.dismiss()
            self._stop_siren_audio()
            self._clear_session()
            self.user_id = 0
            self.user_name = ""
            self.first_name = ""
            self.user_phone = ""
            self.user_postal = "170150"
            self.set_auth_tab("login")
            self.goto_root("auth")

        row.add_widget(make_pill_button("Cerrar sesión", bg=C_PINK, on_release=_do_logout))
        box.add_widget(row)
        mv.add_widget(box)
        mv.open()

    def open_camera_preview_dialog(self, cam: dict):
        box = make_rounded_card(padding=16, spacing=10)
        mv = ModalView(size_hint=(0.92, None), height=dp(350), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header(cam.get("name", "Entrada principal"), mv))
        box.add_widget(Label(text="SIN PAUSA", bold=True, font_size="11sp", color=C_PINK, size_hint_y=None, height=dp(18)))
        preview = Image(size_hint_y=None, height=dp(150), fit_mode="contain")
        try:
            live_tex = self.root.get_screen("main").ids.cam_live_img.texture
            if live_tex:
                preview.texture = live_tex
        except Exception:
            pass
        box.add_widget(preview)

        def on_play(*_):
            mv.dismiss()
            self._post_async(
                "/api/cameras/switch",
                {"source": cam.get("source", "0"), "name": cam.get("name"), "camera_type": cam.get("camera_type", "externa"), "save": True},
                on_done=self.fetch_cameras,
            )
            self.show_toast(f"Reproduciendo {cam.get('name', 'cámara')} en vivo...")

        box.add_widget(make_pill_button("REPRODUCIR", bg=C_PINK, on_release=on_play))
        mv.add_widget(box)
        mv.open()

    def open_add_camera_dialog(self):
        box = make_rounded_card(padding=16, spacing=8)
        mv = ModalView(size_hint=(0.92, None), height=dp(330), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("Añadir cámara", mv))

        name_in = make_dialog_input("NOMBRE DE LA CÁMARA", text="Nueva cámara")
        src_in = make_dialog_input("RED WI-FI / FUENTE (USB o RTSP)", text="1")
        box.add_widget(Label(text="NOMBRE DE LA CÁMARA", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(name_in)
        box.add_widget(Label(text="RED WI-FI / FUENTE (USB O RTSP)", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(src_in)

        def save_cam(*_):
            mv.dismiss()
            src = src_in.text.strip() or "1"
            self._post_async(
                "/api/cameras/switch",
                {"source": src, "name": name_in.text.strip() or "Nueva cámara", "camera_type": "integrada" if src == "0" else "externa", "save": True},
                on_done=self.fetch_cameras,
            )
            self.open_saved_dialog()

        box.add_widget(make_pill_button("Conectar cámara", bg=C_PINK, on_release=save_cam))
        mv.add_widget(box)
        mv.open()

    def open_edit_profile_dialog(self):
        box = make_rounded_card(padding=16, spacing=8)
        mv = ModalView(size_hint=(0.92, None), height=dp(380), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("Editar perfil", mv))
        n_in = make_dialog_input("NOMBRE COMPLETO", text=self.user_name)
        p_in = make_dialog_input("TELÉFONO MÓVIL", text=self.user_phone)
        c_in = make_dialog_input("CÓDIGO POSTAL", text=self.user_postal)
        box.add_widget(Label(text="NOMBRE COMPLETO", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(n_in)
        box.add_widget(Label(text="TELÉFONO MÓVIL", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(p_in)
        box.add_widget(Label(text="CÓDIGO POSTAL", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(c_in)

        def save_prof(*_):
            self.user_name = n_in.text.strip() or self.user_name
            self.first_name = self.user_name.split()[0]
            self.user_phone = p_in.text.strip() or self.user_phone
            self.user_postal = c_in.text.strip() or self.user_postal
            self._save_session()
            mv.dismiss()
            self._post_async("/api/profile/update", {"user_id": self.user_id or 0, "name": self.user_name, "phone": self.user_phone})
            self.open_saved_dialog()

        box.add_widget(make_pill_button("Guardar perfil", bg=C_PINK, on_release=save_prof))
        mv.add_widget(box)
        mv.open()

    def open_change_pin_dialog(self):
        box = make_rounded_card(padding=16, spacing=8)
        mv = ModalView(size_hint=(0.92, None), height=dp(320), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("PIN de seguridad", mv))
        cur_in = make_dialog_input("PIN ACTUAL · 4 DÍGITOS", password=True)
        new_in = make_dialog_input("NUEVO PIN · 4 DÍGITOS", password=True)
        box.add_widget(Label(text="PIN ACTUAL · 4 DÍGITOS", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(cur_in)
        box.add_widget(Label(text="NUEVO PIN · 4 DÍGITOS", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(new_in)

        def save_pin(*_):
            mv.dismiss()
            self._post_async("/api/profile/pin", {"user_id": self.user_id or 0, "current_pin": cur_in.text, "new_pin": new_in.text})
            self.open_saved_dialog()

        box.add_widget(make_pill_button("Actualizar PIN", bg=C_PINK, on_release=save_pin))
        mv.add_widget(box)
        mv.open()

    def open_add_contact_dialog(self):
        box = make_rounded_card(padding=16, spacing=8)
        mv = ModalView(size_hint=(0.92, None), height=dp(380), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("Añadir contacto", mv))
        n_in = make_dialog_input("NOMBRE DEL CONTACTO")
        p_in = make_dialog_input("TELÉFONO", text="+593 ")
        r_in = make_dialog_input("RELACIÓN", text="Familiar")
        box.add_widget(Label(text="NOMBRE DEL CONTACTO", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(n_in)
        box.add_widget(Label(text="TELÉFONO", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(p_in)
        box.add_widget(Label(text="RELACIÓN", font_size="10.5sp", color=C_SOFT, size_hint_y=None, height=dp(16)))
        box.add_widget(r_in)

        def save_cont(*_):
            mv.dismiss()
            self._post_async(
                "/api/contacts",
                {"name": n_in.text.strip(), "phone": p_in.text.strip(), "contact_type": "other"},
                on_done=self.fetch_contacts,
            )
            self.open_saved_dialog()

        box.add_widget(make_pill_button("Añadir contacto", bg=C_PINK, on_release=save_cont))
        mv.add_widget(box)
        mv.open()

    def open_privacy_dialog(self):
        box = make_rounded_card(padding=16, spacing=8)
        mv = ModalView(size_hint=(0.92, None), height=dp(370), background="", background_color=(0, 0, 0, 0), overlay_color=(0.02, 0.04, 0.14, 0.78))
        box.add_widget(self._modal_header("Privacidad y permisos", mv))
        sub = Label(text="Gestiona los accesos y el uso compartido de la ubicación", font_size="12sp", color=C_SOFT, halign="center", size_hint_y=None, height=dp(32))
        sub.bind(size=sub.setter("text_size"))
        box.add_widget(sub)

        box.add_widget(Label(text="Permisos del dispositivo", bold=True, font_size="12sp", color=C_CYAN, size_hint_y=None, height=dp(20)))
        for key, label in (("camera", "Cámara"), ("microphone", "Micrófono"), ("location", "Ubicación")):
            st = "Permitido" if self._perm_states[key] else "Sin activar"
            box.add_widget(Label(text=f"{label}: {st}", font_size="13sp", color=C_CYAN if self._perm_states[key] else C_MUTED, size_hint_y=None, height=dp(24)))

        box.add_widget(make_pill_button("Compartir ubicación", bg=C_BLUE, on_release=lambda *_: (mv.dismiss(), self.share_location_action())))
        sec_btn = Button(text="Permitido", background_normal="", background_color=(0, 0, 0, 0), color=C_CYAN, bold=True, font_size="13sp", size_hint_y=None, height=dp(32))
        sec_btn.bind(on_release=lambda *_: (self._perm_states.update({"camera": True, "microphone": True, "location": True}), mv.dismiss(), self.open_saved_dialog()))
        box.add_widget(sec_btn)
        mv.add_widget(box)
        mv.open()


if __name__ == "__main__":
    SeguridadSOSApp().run()
