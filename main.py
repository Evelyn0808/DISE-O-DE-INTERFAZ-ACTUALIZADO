"""
=============================================================================
SEGURIDAD SOS — LANZADOR PRINCIPAL KIVY PURO
=============================================================================
Delega limpiamente a mobile/main.py (Kivy puro sin KivyMD) para evitar
conflictos de versiones y garantizar compatibilidad tanto desde run_mobile.bat
como desde python main.py.
"""

import sys
from pathlib import Path

MOBILE_DIR = Path(__file__).resolve().parent / "mobile"
if str(MOBILE_DIR) not in sys.path:
    sys.path.insert(0, str(MOBILE_DIR))

from main import SeguridadSOSApp  # noqa: E402


if __name__ == "__main__":
    SeguridadSOSApp().run()
