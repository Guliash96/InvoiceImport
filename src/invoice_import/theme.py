from pathlib import Path

STYLE = """
QDialog, QWidget#page {background:#f5f7fb}
QLabel, QCheckBox, QTabWidget, QTabBar {background:transparent;color:#25364c}
QLabel#headline {background:#124984; color:white; padding:15px; font:600 13pt 'Segoe UI'; border-radius:7px}
QLabel#title {font:600 17pt 'Segoe UI';color:#182b45}
QLabel#section {font:600 12pt 'Segoe UI';color:#132e52}
QLabel#muted {color:#57697f}
QLabel#preview {background:#edf5ff; border:1px solid #d5e6fb; border-radius:6px; padding:10px; color:#153f71}
QLabel#status {border-radius:11px; padding:3px 11px; font:600 9pt 'Segoe UI'}
QFrame#mast {background:#103e78;border:none}
QFrame#mast QLabel {color:white;background:transparent}
QFrame#mast QLabel#brand {font:600 15pt 'Segoe UI'}
QFrame#mast QLabel#firm {font:600 11pt 'Segoe UI'}
QFrame#mast QLabel#badge {background:#255a98;border:1px solid #5981b3;border-radius:4px;padding:3px 8px;font:600 9pt 'Segoe UI'}
QFrame#panel {background:white;border:1px solid #d9e1ed;border-radius:8px}
QPushButton {background:white;border:1px solid #c9d3e1;border-radius:5px;padding:7px 13px;color:#213b58;font:600 10pt 'Segoe UI'}
QPushButton:hover {background:#e8f2ff; border-color:#8aafd9}
QPushButton:pressed {background:#dae8ff}
QPushButton[primary="true"] {background:#0b62c4;color:white;border:1px solid #0b62c4}
QPushButton[primary="true"]:hover {background:#064e9f}
QPushButton:disabled,QPushButton[primary="true"]:disabled {background:#e9edf3;color:#748296;border:1px solid #dce3ec}
QPushButton#link {background:transparent;border:none;color:#155da9;padding:5px 8px}
QPushButton#link:hover {background:#e6effc}
QPushButton#link:disabled {color:#79899c}
QLineEdit,QComboBox {background:white;border:1px solid #cbd6e5;border-bottom-color:#9cacc1; border-radius:5px;padding:6px 9px;min-height:18px;color:#1b324d;selection-background-color:#1a68b7;selection-color:white}
QComboBox QLineEdit {border:none;padding:0}
QComboBox::drop-down {border:none;width:24px}
QComboBox::down-arrow {image:url("__ARROW__");width:13px;height:13px}
QLineEdit:focus,QComboBox:focus {border:1px solid #3081d1;border-bottom:2px solid #0961be}
QComboBox QAbstractItemView {background:white;selection-background-color:#e1eeff;selection-color:#14447e}
QTableWidget,QListWidget {background:white; border:1px solid #d9e1ec; border-radius:7px; padding:0px;gridline-color:#eef2f5; selection-color:#112e51; selection-background-color:#e1eeff; alternate-background-color:#fbfcfe;outline:none}
QTableWidget::item {border-bottom:1px solid #edf1f6;padding:0px 10px}
QTableWidget::item:hover {background:#eff6ff}
QTableWidget::item:selected {background:#e1eeff;color:#113763}
QHeaderView {background:#f9fbfe}
QHeaderView::section {background:#f7f9fd; color:#52657f; border:none; border-bottom:1px solid #dbe3ee; padding:10px; font:600 10pt 'Segoe UI'}
QTabWidget::pane {border:none;border-top:1px solid #d9e2ef;background:#f5f7fb}
QTabBar::tab {padding:12px 16px; color:#44566e;background:transparent; border:none;border-bottom:3px solid transparent; font:600 10pt 'Segoe UI'}
QTabBar::tab:hover {background:#ecf2fb}
QTabBar::tab:selected {color:#0a5cb6;border-bottom:3px solid #0b62c4}
QCheckBox {spacing:8px}
QCheckBox::indicator {width:15px;height:15px;border-radius:4px;background:white;border:1px solid #71869d}
QCheckBox::indicator:checked {background:#0b62c4;border-color:#0b62c4;image:url("__CHECK__")}
QWidget#editor QTabBar::tab {padding:6px 8px}
QWidget#editor QLineEdit,QWidget#editor QComboBox {padding:3px 6px}
QWidget#editor QPushButton {padding:5px 8px}
QWidget#editor QHeaderView::section {padding:6px}
""".replace("__CHECK__",Path(__file__).with_name("check.svg").as_posix()).replace("__ARROW__",Path(__file__).with_name("chevron.svg").as_posix())
