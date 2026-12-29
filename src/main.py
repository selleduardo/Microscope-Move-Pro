import datetime
import sys
import traceback
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QMessageBox

from gui.MainWindow import MainWindow

ERROR_LOG = Path(__file__).resolve().parent.parent / "errors.log"


def excepthook(exc_type, exc_value, exc_tb):
    """
    PyQt6 aborts the whole application on an unhandled exception inside a
    slot. Log it and warn the user instead, so a bug in one action does not
    close the program while the stage is in use.
    """
    text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
    sys.stderr.write(text)
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as log:
            log.write(f"--- {datetime.datetime.now().isoformat(timespec='seconds')}\n{text}\n")
    except OSError:
        pass
    if QApplication.instance() is not None:
        QMessageBox.critical(None, "Unexpected error",
                             f"{exc_type.__name__}: {exc_value}\n\n"
                             f"The action was interrupted. Details were saved to:\n{ERROR_LOG}")


if __name__ == "__main__":
    sys.excepthook = excepthook
    app = QApplication(sys.argv)
    window = MainWindow()

    sys.exit(app.exec())
