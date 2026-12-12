"""Exit codes shared by the app wrapper, watchdog and completion handler."""


class WrapperExit:
    """Exit codes of script_wrapper.py (the process that runs main.py)."""

    SUCCESS = 0  # main.py finished; result.json written
    APP_FAILED = 1  # exception/SystemExit(non-zero)/Ctrl+C in main.py; traceback.json written
    WRAPPER_FAILED = 2  # the wrapper itself failed; traceback.json written
    INIT_FAILED = 3  # the wrapper failed before it could write reports


class ExitMode:
    """Outcome the watchdog passes to process_exit.py."""

    SUCCESS = 10
    APP_EXIT = 11  # see traceback.json: SystemExit, exception, Ctrl+C
    WRAPPER_ERROR = 12
    WATCHDOG_ERROR = 13
    NO_REPORT = 14  # the interpreter ended without its completion report


# The mapping applies only when the wrapper also wrote a matching result.json.
EXIT_MODE_FOR_WRAPPER_EXIT = {
    WrapperExit.SUCCESS: ExitMode.SUCCESS,
    WrapperExit.APP_FAILED: ExitMode.APP_EXIT,
    WrapperExit.WRAPPER_FAILED: ExitMode.WRAPPER_ERROR,
}


def exit_code_is_success(code: object) -> bool:
    """Only None and integer zero (including False) count as a successful SystemExit."""
    return code is None or (isinstance(code, int) and code == 0)
