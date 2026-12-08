"""Estilo visual (tema oscuro) y textos comunes."""

ACCENT = "#e6bd68"

QSS = """
QWidget { background-color: #101116; color: #edf0f5; font-size: 13px; }
QMainWindow, QDialog { background-color: #101116; }
QWidget#sidebar { background-color: #14161d; }
QFrame#composer { background-color: #171920; border: 1px solid #30333d; border-radius: 14px; }
QFrame#divider { color: #292c34; }
QScrollArea#conversationView, QWidget#conversationBody { background-color: #101116; border: none; }
QFrame#bubbleUser { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3b3123, stop:1 #2b2419);
    border: 1px solid #5b4828; border-radius: 20px; border-bottom-right-radius: 6px; }
QFrame#bubbleAssistant { background-color: #1a1d25; border: 1px solid #2c303b;
    border-radius: 20px; border-bottom-left-radius: 6px; }
QFrame#bubbleNotice { background-color: #281f1c; border: 1px solid #4a3a30; border-radius: 16px; }
QFrame#fileCard { background-color: #1b2722; border: 1px solid #294434; border-radius: 18px;
    border-bottom-left-radius: 6px; }
QFrame#welcomeBox { background: transparent; border: none; }
QLabel#bubbleText { background: transparent; color: #edf0f5; font-size: 14px; }
QLabel#bubbleAuthor { background: transparent; color: #a89873; font-size: 10px; font-weight: 700;
    letter-spacing: 1px; padding: 0 8px; }
QPlainTextEdit#messageInput { background: transparent; border: 0; padding: 5px; }
QTextEdit, QPlainTextEdit, QLineEdit, QListWidget, QComboBox, QSpinBox, QTableWidget {
    background-color: #181a21; border: 1px solid #30333d; border-radius: 9px; padding: 8px;
    selection-background-color: #755b2e; selection-color: #fffaf0;
}
QTextEdit:focus, QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus { border: 1px solid #d4ad5d; }
QPushButton { background-color: #20232c; border: 1px solid #353944; border-radius: 9px; padding: 9px 16px; min-height: 18px; }
QPushButton:hover { background-color: #2a2d37; border-color: #b9954f; }
QPushButton:disabled { color: #777d8a; background-color: #191b21; }
QPushButton#primary { background-color: #8d6d32; border-color: #d4ad5d; color: #fffaf0; font-weight: 650; }
QPushButton#primary:hover { background-color: #a47d39; }
QPushButton#danger { background-color: #512a30; border-color: #8e454f; }
QTabWidget::pane { border: 1px solid #30333d; border-radius: 10px; top: -1px; }
QTabBar::tab { background: #17191f; color: #aab0bc; padding: 10px 15px; border: 1px solid #30333d; border-bottom: none;
    border-top-left-radius: 9px; border-top-right-radius: 9px; margin-right: 3px; }
QTabBar::tab:selected { background: #24262d; color: #e6bd68; }
QGroupBox { background-color: #14161c; border: 1px solid #30333d; border-radius: 10px; margin-top: 18px; padding: 14px 12px 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #e6bd68; }
QLabel#muted { color: #969daa; }
QLabel#title { font-size: 21px; font-weight: 700; color: #f0d28d; }
QLabel#ok { color: #81d7a0; }
QLabel#error { color: #ff8585; }
QStatusBar { color: #969daa; background-color: #101116; }
QSplitter::handle { background-color: #30333d; width: 1px; }
QListWidget::item { border-radius: 6px; padding: 7px; }
QListWidget::item:hover { background: #23252d; }
QListWidget::item:selected { background: #30291e; color: #f3d88f; }
QListWidget#settingsNav { background: #14161d; border: 0; padding: 4px; }
QListWidget#settingsNav::item { color: #a8adba; border-radius: 8px; padding: 12px 13px; margin: 2px 0; }
QListWidget#settingsNav::item:hover { background: #20222a; color: #f0f0f2; }
QListWidget#settingsNav::item:selected { background: #30291e; color: #f0d28d; border-left: 3px solid #e6bd68; }
QCheckBox, QRadioButton { spacing: 8px; }
QScrollBar:vertical { background: #111319; width: 11px; margin: 2px; }
QScrollBar::handle:vertical { background: #3b3e47; border-radius: 5px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: #101116; }
QLineEdit#conversationSearch { background: #1a1c23; border-radius: 10px; }
QPushButton#quiet { background: transparent; border-color: transparent; color: #a8adba; }
QPushButton#quiet:hover { background: #262830; color: #edf0f5; }
QLabel#eyebrow { color: #858b98; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
QLabel#statusPill { background: #1b2722; color: #83d6a0; border: 1px solid #294434; border-radius: 9px; padding: 5px 9px; }
QLabel#statusOffline { background: #2d2119; color: #e4b67b; border: 1px solid #57412a; border-radius: 9px; padding: 5px 9px; }
QLabel#statusPending { background: #20222a; color: #aab0bc; border: 1px solid #353944; border-radius: 9px; padding: 5px 9px; }
"""

TONE_LABELS = {
    "cercano": "Cercano y amable",
    "formal": "Formal y preciso",
    "directo": "Directo y breve",
    "divertido": "Divertido",
    "tecnico": "Técnico y detallado",
    "personalizado": "Personalizado (según mi descripción)",
}
LANGUAGE_LABELS = {"auto": "El mismo idioma en que le escribo", "es": "Español", "en": "English",
                   "pt": "Português", "fr": "Français", "de": "Deutsch", "it": "Italiano"}
