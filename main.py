"""GhostCode AI entry point.

Runs as a standard user (asInvoker).  No console is required for normal
operation, and no window is required for the agent to work.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from app.application import Application
from app.controller import ApplicationController
from app.selftest import run_selftest, write_report
from app.single_instance import SingleInstance
from config.config_manager import ConfigManager
from config.defaults import (
    APP_NAME,
    APP_ORGANIZATION,
    APP_SHORT_NAME,
    APP_USER_MODEL_ID,
    APP_VERSION,
    EXIT_ALREADY_RUNNING,
    EXIT_OK,
    EXIT_SELF_TEST_FAILED,
)
from core.logging_setup import configure_logging
from ui.icons import app_icon
from ui.styles import APP_STYLESHEET
from windows.native_api import enable_dpi_awareness

log = logging.getLogger(__name__)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="GhostCodeAI",
        description="Tray-first AI coding agent for Windows.",
    )
    parser.add_argument("--settings", action="store_true", help="Open Settings on launch")
    parser.add_argument("--background", action="store_true", help="Start silently in the tray (default)")
    parser.add_argument("--shutdown", action="store_true", help="Ask a running instance to exit")
    parser.add_argument("--selftest", action="store_true", help="Run headless diagnostics and exit")
    parser.add_argument("--selftest-output", type=Path, default=None, help="Where to write the self-test JSON")
    parser.add_argument("--version", action="store_true", help="Print the version and exit")
    return parser.parse_args(argv)


def _set_app_user_model_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:
        log.debug("Could not set the AppUserModelID", exc_info=True)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(list(sys.argv[1:] if argv is None else argv))

    if args.version:
        if sys.stdout is not None:
            print(f"{APP_NAME} {APP_VERSION}")
        return EXIT_OK

    if args.selftest:
        report = run_selftest()
        path = write_report(report, args.selftest_output)
        if sys.stdout is not None:
            print(f"Self-test {'PASSED' if report['ok'] else 'FAILED'} — {path}")
        return EXIT_OK if report["ok"] else EXIT_SELF_TEST_FAILED

    enable_dpi_awareness()
    _set_app_user_model_id()

    qapp = QApplication([APP_SHORT_NAME])
    qapp.setApplicationName(APP_NAME)
    qapp.setApplicationVersion(APP_VERSION)
    qapp.setOrganizationName(APP_ORGANIZATION)
    qapp.setWindowIcon(app_icon())
    qapp.setStyleSheet(APP_STYLESHEET)
    qapp.setQuitOnLastWindowClosed(False)

    instance = SingleInstance()
    if args.shutdown:
        instance.notify_existing("exit")
        return EXIT_OK
    if not instance.acquire():
        instance.notify_existing("show")
        return EXIT_ALREADY_RUNNING

    config_manager = ConfigManager()
    config = config_manager.load()
    log_file = configure_logging(
        config_manager.log_dir,
        level=config.advanced.log_level,
        debug=config.advanced.debug_mode,
    )
    log.info("%s %s starting (log: %s)", APP_NAME, APP_VERSION, log_file)
    log.info("Executable: %s | frozen: %s", sys.executable, bool(getattr(sys, "frozen", False)))

    controller = ApplicationController(config, config_manager)
    application: Application | None = None
    exit_code = EXIT_OK
    try:
        application = Application(qapp, controller, config_manager)
        instance.activated.connect(application.open_settings)
        instance.shutdown_requested.connect(application.request_quit)
        application.start(show_settings=args.settings)
        exit_code = qapp.exec()
    except Exception:
        log.exception("Fatal startup error")
        try:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.critical(
                None,
                APP_NAME,
                "GhostCode AI could not start.\n\n"
                f"See the log for details:\n{config_manager.log_dir / 'ghostcode.log'}",
            )
        except Exception:
            pass
        exit_code = 1
    finally:
        if application is not None:
            application.shutdown()
        log.info("%s stopped", APP_NAME)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
