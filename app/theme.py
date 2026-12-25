"""Colours and the Qt style sheet, the same look as the mockup (dark panels, amber accent)."""
import sys
from pathlib import Path

CHECK = (Path(__file__).parent / "assets" / "check.svg").as_posix()

BG = "#101114"
PANEL = "#17181c"
PANEL2 = "#1d1f24"
BORDER = "#26282e"
BORDER2 = "#33363e"
TEXT = "#e8e9ec"
TEXT2 = "#a9acb5"
TEXT3 = "#8d909a"
ACCENT = "#f2b24c"
ACCENT_BG = "#2e2512"
OK = "#4cd07d"
OK_TEXT = "#7fe0a3"
ERROR = "#ff8a7a"

# fonts by platform; on Windows the style sheet is the same as before (Segoe UI, Consolas)
if sys.platform == "win32":
    UI_FONT, MONO_FAMILY = '"Segoe UI"', "Consolas"
elif sys.platform == "darwin":
    UI_FONT, MONO_FAMILY = '".AppleSystemUIFont", "Helvetica Neue"', "Menlo"
else:
    UI_FONT, MONO_FAMILY = '"Noto Sans", "DejaVu Sans"', "DejaVu Sans Mono"
MONO_FONT = f'"{MONO_FAMILY}"' if " " in MONO_FAMILY else MONO_FAMILY

QSS = f"""
* {{ font-family: {UI_FONT}, "Inter", sans-serif; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page {{ background: {BG}; }}
QWidget#header {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QLabel#brand {{ font-size: 13pt; font-weight: 700; }}
QLabel#h1 {{ font-size: 20pt; font-weight: 800; }}
QLabel#h2 {{ font-size: 13pt; font-weight: 700; }}
QLabel#muted {{ color: {TEXT2}; }}
QLabel#cardTitle {{ font-size: 13pt; font-weight: 700; }}
QLabel:disabled {{ color: {TEXT3}; }}
QLabel#faint {{ color: {TEXT3}; font-size: 9pt; }}
QLabel#ok {{ color: {OK_TEXT}; }}
QLabel#error {{ color: {ERROR}; }}
QFrame#card {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}

QPushButton {{ background: {PANEL2}; border: 1px solid {BORDER2}; border-radius: 8px; padding: 8px 14px; min-height: 22px; }}
QPushButton:hover {{ border-color: #4a4d57; }}
QPushButton:disabled {{ color: {TEXT3}; border-style: dashed; }}
QPushButton#primary {{ background: {ACCENT}; color: #1a1305; border: none; font-weight: 700; }}
QPushButton#primary:hover {{ background: #ffc266; }}
QPushButton#primary:disabled {{ background: #3a3220; color: #bfa36a; }}

QPushButton#nav {{ background: transparent; border: none; color: {TEXT2}; padding: 8px 14px; }}
QPushButton#nav:hover {{ color: {TEXT}; }}
QPushButton#nav:checked {{ background: #262830; color: #ffffff; font-weight: 600; }}

QPushButton#pedalCard {{ background: {PANEL}; border: 1px solid {BORDER2}; border-radius: 14px; padding: 0; min-height: 96px; min-width: 220px; }}
QPushButton#pedalCard:hover {{ border-color: #5a5d68; }}
QPushButton#pedalCard:checked {{ border: 2px solid {ACCENT}; background: #1f1c14; }}

QLabel#pill {{ border: 1px solid #2c4a37; background: #14231a; border-radius: 13px; padding: 4px 12px; font-size: 9pt; }}
QLabel#pillOff {{ border: 1px solid {BORDER2}; background: {PANEL2}; border-radius: 13px; padding: 4px 12px; font-size: 9pt; color: {TEXT2}; }}

QCheckBox {{ spacing: 8px; margin-left: 10px; }}
QFrame#irCard QCheckBox {{ spacing: 6px; margin-left: 0; color: #c5c8cf; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #5b5f6a; border-radius: 4px; background: {PANEL2}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{CHECK}"); }}
QLineEdit, QComboBox, QPlainTextEdit, QListWidget {{ background: {PANEL2}; border: 1px solid {BORDER2}; border-radius: 6px; padding: 5px 8px; selection-background-color: {ACCENT_BG}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled {{ color: {TEXT3}; }}
QLineEdit {{ font-family: {MONO_FONT}, monospace; font-size: 11pt; }}
QComboBox QAbstractItemView {{ background: {PANEL2}; border: 1px solid {BORDER2}; selection-background-color: #2a2c33; }}
QListWidget#irList {{ padding: 4px; outline: none; }}
QListWidget#irList::item {{ padding: 8px 6px; border-radius: 6px; }}
QListWidget#irList::item:selected {{ background: {ACCENT_BG}; color: #ffe0a8; }}
QListWidget#irList::item:hover:!selected {{ background: #22242a; }}
QPlainTextEdit#log {{ font-family: {MONO_FONT}, monospace; font-size: 8.5pt; color: {TEXT2}; }}

QPushButton#seg {{ border-radius: 0; padding: 6px 14px; min-width: 44px; font-family: {MONO_FONT}, monospace; }}
QPushButton#seg[pos="first"] {{ border-top-left-radius: 7px; border-bottom-left-radius: 7px; }}
QPushButton#seg[pos="last"] {{ border-top-right-radius: 7px; border-bottom-right-radius: 7px; }}
QPushButton#seg:checked {{ background: {ACCENT}; color: #1a1305; border-color: {ACCENT}; font-weight: 700; }}

QProgressBar {{ background: #24262c; border: none; border-radius: 5px; }}
QProgressBar#meter::chunk {{ background: {OK}; border-radius: 5px; }}
QProgressBar#meterFull::chunk {{ background: #e5534b; border-radius: 5px; }}
QProgressBar#flashBar, QProgressBar#flashBarDone, QProgressBar#flashBarStop {{ background: #23252b; border: none; border-radius: 4px; }}
QProgressBar#flashBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QProgressBar#flashBarDone::chunk {{ background: {OK}; border-radius: 4px; }}
QProgressBar#flashBarStop::chunk {{ background: #c9563f; border-radius: 4px; }}
QProgressBar#fitBar {{ background: #23252b; border: none; border-radius: 3px; }}
QProgressBar#fitBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QLabel#fitText {{ font-size: 8.5pt; color: #a9acb5; }}
QLabel#step {{ font-weight: 700; color: {TEXT}; margin-top: 4px; }}
QLabel#stepDone {{ font-weight: 700; color: {OK_TEXT}; margin-top: 4px; }}
QFrame#sep {{ color: {BORDER}; background: {BORDER}; max-height: 1px; border: none; }}
QPushButton#nav:disabled {{ color: #4a4d57; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #34373f; border-radius: 4px; min-height: 24px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #34373f; border-radius: 4px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QFrame#side {{ background: #141519; border-right: 1px solid {BORDER}; }}
QLabel#caps {{ font-size: 8.5pt; color: {TEXT2}; letter-spacing: 1px; }}
QMenu {{ background: {PANEL2}; border: 1px solid {BORDER2}; border-radius: 8px; padding: 4px; color: {TEXT}; }}
QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_BG}; color: #ffe0a8; }}
QMenu::item:disabled {{ color: {TEXT3}; }}
QListWidget#patchList {{ background: transparent; border: none; padding: 0; outline: none; }}
QListWidget#patchList::item {{ padding: 7px 8px; border-radius: 7px; }}
QListWidget#patchList::item:selected {{ background: #262830; color: #ffffff; }}
QListWidget#patchList::item:hover:!selected {{ background: #1c1d22; }}
QFrame#banner {{ background: #1d1f24; border: 1px solid {BORDER2}; border-radius: 10px; }}
QLineEdit#patchName {{ font-family: {UI_FONT}; font-size: 22pt; font-weight: 800; color: #ffffff; background: transparent; border: none; border-bottom: 1px solid #3a3d45; border-radius: 0; padding: 0 0 2px 0; min-width: 260px; }}
QLineEdit#patchName:focus {{ border-bottom-color: {ACCENT}; }}
QLineEdit#patchRename {{ font-family: {UI_FONT}; font-size: 10pt; color: #ffffff; background: #15161a; border: 1px solid {ACCENT}; border-radius: 5px; padding: 0 4px; }}
QLabel#patchFloat {{ background: #2e2512; border: 1px solid {ACCENT}; border-radius: 7px; padding: 0 8px; color: #ffe0a8; }}
QLabel#mono {{ font-family: {MONO_FONT}, monospace; font-size: 11pt; }}
QLabel#strong {{ font-weight: 600; }}
QLabel#dspNum {{ font-family: {MONO_FONT}, monospace; font-size: 16pt; color: {OK}; }}
QLabel#dspWarn {{ font-family: {MONO_FONT}, monospace; font-size: 16pt; color: {ACCENT}; }}
QLabel#dspBad {{ font-family: {MONO_FONT}, monospace; font-size: 16pt; color: #ff6b5a; }}
QFrame#boardWrap {{ background: #5a3a23; border: 1px solid #3b2a1c; border-radius: 14px; }}
QLabel#boardTitle {{ color: #f0e4d2; font-size: 8.5pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#boardHint {{ color: #f0e4d2; font-size: 8.5pt; background: rgba(10,10,12,0.6); border-radius: 9px; padding: 3px 10px; }}
QScrollArea#boardScroll {{ background: transparent; }}
QLabel#knobName {{ color: #c5c8cf; }}
QPushButton#chip {{ border-radius: 13px; padding: 4px 11px; min-height: 18px; font-size: 9pt; }}
QPushButton#chip:checked {{ border-color: {ACCENT}; background: {ACCENT_BG}; }}
QListWidget#library {{ outline: none; }}
QListWidget#library::item {{ padding: 6px 6px; border-radius: 6px; }}
QListWidget#library::item:hover {{ background: #26282e; }}
QTreeWidget#fxTree, QTableWidget#fxParams {{ background: {PANEL2}; alternate-background-color: #202228; color: {TEXT}; border: 1px solid {BORDER2}; border-radius: 6px; outline: none; gridline-color: #2a2d34; }}
QTreeWidget#fxTree::item {{ padding: 3px 2px; }}
QTreeWidget#fxTree::item:selected, QTableWidget#fxParams::item:selected {{ background: {ACCENT_BG}; color: #ffe0a8; }}
QTreeWidget#fxTree::item:hover:!selected {{ background: #26282e; }}
QHeaderView::section {{ background: {PANEL}; color: {TEXT2}; border: none; border-bottom: 1px solid {BORDER2}; padding: 5px 6px; }}
QFrame#fxCard {{ background: {PANEL}; border: 1px solid #262830; border-radius: 10px; }}
QFrame#fxCard:hover {{ background: #202228; border-color: #3a3d46; }}
QTableWidget#fxParams QLineEdit {{ padding: 2px 4px; border-radius: 3px; }}
QSlider::groove:horizontal {{ height: 4px; background: #33363e; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: #f4f5f7; border: 2px solid {ACCENT}; }}
QSlider::handle:horizontal:disabled {{ background: #55585f; border-color: #55585f; }}
QSlider::sub-page:horizontal:disabled {{ background: #55585f; }}
QStatusBar {{ background: {PANEL}; color: {OK_TEXT}; }}
QFrame#chain {{ background: rgba(10,10,12,0.82); border: 1px solid #2a2b30; border-radius: 10px; }}
QLabel#chainEnd {{ color: #b4b7bf; font-size: 8pt; font-weight: 600; letter-spacing: 1px; padding: 0 8px; }}
QFrame#wire {{ background: #555862; border: none; }}
QPushButton#chainItem {{ background: {PANEL2}; border: 1px solid {BORDER2}; border-radius: 6px; padding: 5px 10px; min-height: 18px; font-size: 9pt; }}
QPushButton#chainItem[sel="true"] {{ border-color: {ACCENT}; }}
QPushButton#chainItem[off="true"] {{ color: {TEXT3}; }}
QPushButton#chainItem[drop="true"] {{ border: 2px dashed {ACCENT}; background: {ACCENT_BG}; }}
QPushButton#chainItem[lifted="true"] {{ color: transparent; border: 1px dashed #555862; background: transparent; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {BORDER2}; }}
QLabel#sideTitle {{ color: {TEXT2}; font-size: 9pt; letter-spacing: 1px; padding: 0 10px 8px 10px; }}
QPushButton#sideItem {{ text-align: left; padding: 10px; border: none; border-radius: 8px; background: transparent; color: #c5c8cf; }}
QPushButton#sideItem:hover {{ background: #1d1f24; }}
QPushButton#sideItem:checked {{ background: #262830; color: {TEXT}; }}
QScrollArea#pageScroll {{ background: {BG}; }}
QLabel#h3 {{ font-weight: 600; }}
QLabel#warn {{ color: {ACCENT}; }}
QLabel#path {{ font-family: {MONO_FONT}, monospace; color: #c5c8cf; padding: 7px 10px; border-radius: 6px; background: {PANEL2}; border: 1px solid {BORDER2}; }}
QFrame#subcard {{ background: #1a1b20; border: 1px solid #2a2c33; border-radius: 10px; }}
QFrame#okBox {{ background: #14231a; border: 1px solid #2c4a37; border-radius: 10px; }}
QLabel#okText {{ color: #b9d8c4; }}
QPushButton#danger {{ border: 1px solid #4a2a26; background: #221615; color: #ff9a8c; }}
QPushButton#danger:hover {{ background: #2c1a18; }}
QRadioButton#option {{ padding: 12px 14px; border-radius: 10px; border: 1px solid #2c2e35; background: #1a1b20; spacing: 12px; }}
QRadioButton#option:checked {{ border-color: {ACCENT}; background: {ACCENT_BG}; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 8px; border: 2px solid #5b5f6a; background: transparent; }}
QRadioButton::indicator:checked {{ border: 5px solid {ACCENT}; width: 8px; height: 8px; }}
QPushButton#modeCard {{ text-align: left; padding: 12px 14px; border-radius: 10px; border: 1px solid #2c2e35; background: #1a1b20; color: {TEXT}; }}
QPushButton#modeCard:hover {{ border-color: #4a4d56; }}
QPushButton#modeCard:checked {{ border-color: {ACCENT}; background: {ACCENT_BG}; }}
QFrame#sideRight {{ background: #141519; border-left: 1px solid {BORDER}; }}
QFrame#irCard {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px; }}
QFrame#graphPanel {{ background: #111216; border: 1px solid #2a2c33; border-radius: 10px; }}
QFrame#dropZone {{ background: #15161a; border: 2px dashed #3a3d45; border-radius: 12px; }}
QFrame#irRow {{ background: #1a1b20; border: 1px solid #2c2e35; border-radius: 8px; }}
QPushButton#iconBtn {{ padding: 0; min-height: 0; min-width: 30px; max-width: 30px; border-radius: 6px; }}
QFrame#warnBox {{ background: #241a10; border: 1px solid #5a4520; border-radius: 12px; }}
QLabel#warnText {{ color: #f1d9ad; }}
QFrame#dangerBox {{ background: #221615; border: 1px solid #4a2a26; border-radius: 10px; }}
QLabel#dangerText {{ color: #f0c2ba; }}
QLabel#lcd {{ background: #0b2a1d; border: 2px solid #1f5a3e; border-radius: 6px; color: #7ff0b0; font-family: {MONO_FONT}, monospace; font-size: 8pt; }}
QLabel#irPos {{ font-family: {MONO_FONT}, monospace; font-size: 14pt; color: {ACCENT}; }}
QLabel#tiny {{ color: {TEXT2}; font-size: 8pt; }}
QLabel#mono {{ font-family: {MONO_FONT}, monospace; }}
QLabel#badge {{ font-size: 9pt; padding: 3px 8px; border-radius: 10px; background: {ACCENT_BG}; color: {ACCENT}; border: 1px solid #5a4520; }}
QPushButton#arrow {{ min-width: 40px; max-width: 44px; min-height: 26px; max-height: 28px; padding: 0; border-radius: 6px; }}
QPushButton#tap {{ min-width: 52px; min-height: 34px; padding: 0 6px; border-radius: 8px; font-family: {MONO_FONT}, monospace; }}
QPushButton#tap:checked {{ border-color: {ACCENT}; background: {ACCENT_BG}; }}
QPushButton#graphBtn {{ min-height: 34px; padding: 0 12px; border-radius: 8px; }}
QPushButton#graphBtn:checked {{ border-color: {ACCENT}; background: {ACCENT_BG}; }}
QPushButton#remove {{ min-width: 40px; max-width: 40px; min-height: 40px; max-height: 40px; padding: 0; border-radius: 8px; border: 1px solid #4a2a26; background: #221615; color: #ff9a8c; }}
QPushButton#resOpt {{ text-align: left; padding: 6px 12px; min-height: 58px; border-radius: 8px; border: 1px solid {BORDER2}; background: #1a1b20; }}
QPushButton#resOpt:checked {{ background: #1f1c14; }}
QLabel#errPill {{ font-family: {MONO_FONT}, monospace; font-size: 8.5pt; padding: 1px 7px; border-radius: 9px; color: #7fe0a3; border: 1px solid #2c4a37; background: #14231a; }}
QLabel#errPillBad {{ font-family: {MONO_FONT}, monospace; font-size: 8.5pt; padding: 1px 7px; border-radius: 9px; color: {ACCENT}; border: 1px solid #5a4520; background: #241a10; }}
QFrame#filterBox {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#filter {{ border: none; border-radius: 7px; background: transparent; color: #c5c8cf; padding: 0 12px; min-height: 34px; }}
QPushButton#filter:checked {{ background: #2e2512; color: {ACCENT}; font-weight: 600; }}
QLabel#stepBadge {{ border-radius: 14px; background: #262830; color: {TEXT2}; font-weight: 700; }}
QLabel#stepBadgeOn {{ border-radius: 14px; background: {ACCENT}; color: #1a1305; font-weight: 700; }}
QLabel#stepText {{ color: {TEXT2}; }}
QLabel#stepStatus {{ color: {TEXT2}; font-weight: 600; }}
QLabel#stepOk {{ color: {OK_TEXT}; font-weight: 600; }}
QLabel#stepWarn {{ color: {ACCENT}; font-weight: 600; }}
QDoubleSpinBox {{ background: {PANEL2}; border: 1px solid {BORDER2}; border-radius: 8px; padding: 7px; color: {TEXT}; }}
"""
