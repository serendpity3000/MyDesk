"""Application typography. Notebook documents keep their own content fonts."""

from pathlib import Path

from PySide6.QtCore import QLocale
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication


FONT_FILE = Path(__file__).resolve().parent / "assets" / "fonts" / "NunitoSans.ttf"
UI_FAMILY = "Nunito Sans"


def install_application_font(app: QApplication) -> None:
    font_id = QFontDatabase.addApplicationFont(str(FONT_FILE))
    families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
    primary = UI_FAMILY if UI_FAMILY in families else "Segoe UI"

    # Han characters can have different glyphs in each locale. Prefer the
    # local system font for shared characters and retain fallbacks for mixed text.
    fallbacks = ["Microsoft YaHei UI", "Microsoft JhengHei UI", "Yu Gothic UI", "Malgun Gothic"]
    locale = QLocale.system()
    preferred = {
        QLocale.Language.Japanese: "Yu Gothic UI",
        QLocale.Language.Korean: "Malgun Gothic",
    }.get(locale.language())
    if locale.script() == QLocale.Script.TraditionalHanScript:
        preferred = "Microsoft JhengHei UI"
    if preferred:
        fallbacks.remove(preferred)
        fallbacks.insert(0, preferred)
    font = QFont(primary, 10, QFont.Weight.Normal)
    font.setFamilies([primary, *fallbacks, "Segoe UI"])
    app.setFont(font)


def ui_font(size: int, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    font = QApplication.font()
    font.setPointSize(size)
    font.setWeight(weight)
    return font
