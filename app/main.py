import os

os.environ.setdefault(
    "QT_LOGGING_RULES",
    "qt.multimedia.ffmpeg.warning=false;qt.multimedia.ffmpeg.info=false;qt.multimedia.ffmpeg.debug=false",
)
os.environ.setdefault("QT_FFMPEG_LOGLEVEL", "quiet")

import sys

from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("PDF Reader TTS")

    window = MainWindow()
    window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

