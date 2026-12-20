"""Exceptions and process exit codes shared by the library, CLI and MCP server.

Each error subclasses the builtin exception the code raised before
(KeyError / FileNotFoundError / ValueError), so existing callers that catch
those — the GUI shows str(e) in a message box — keep working.
"""

EXIT_OK = 0
EXIT_INTERNAL = 1        # unexpected failure (a bug, or a legacy command failed)
EXIT_USAGE = 2           # bad command line / malformed argument
EXIT_NOT_FOUND = 3       # PDK, device, corner or LUT file does not exist
EXIT_OUT_OF_RANGE = 4    # request lies outside what the LUT covers
EXIT_SIMULATOR = 5       # Spectre missing or failed


class VlutError(Exception):
    """Base class: carries a machine-readable code, exit status and a hint."""
    code = "internal"
    exit_code = EXIT_INTERNAL

    def __init__(self, message, hint=None, **details):
        Exception.__init__(self, message)
        self.message = message
        self.hint = hint
        self.details = details

    def __str__(self):                 # KeyError would add quotes
        return self.message

    def to_dict(self):
        d = dict(code=self.code, message=self.message)
        if self.hint:
            d["hint"] = self.hint
        if self.details:
            d["details"] = self.details
        return d


class UsageError(VlutError, ValueError):
    code = "usage"
    exit_code = EXIT_USAGE


class NotFoundError(VlutError, KeyError):
    code = "not_found"
    exit_code = EXIT_NOT_FOUND


class LutNotFoundError(VlutError, FileNotFoundError):
    code = "lut_not_found"
    exit_code = EXIT_NOT_FOUND


class OutOfRangeError(VlutError, ValueError):
    code = "out_of_range"
    exit_code = EXIT_OUT_OF_RANGE


class SimulatorError(VlutError, RuntimeError):
    code = "simulator"
    exit_code = EXIT_SIMULATOR
