class LedgerError(Exception):
    status = 400
    code = "error"

    def __init__(self, message: str, field: str | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.field = field
        if code is not None:
            self.code = code


class Invalid(LedgerError):
    status = 422
    code = "invalid"


class Unauthorized(LedgerError):
    status = 401
    code = "unauthorized"


class Forbidden(LedgerError):
    status = 403
    code = "forbidden"


class NotFound(LedgerError):
    status = 404
    code = "not_found"


class MethodNotAllowed(LedgerError):
    status = 405
    code = "method_not_allowed"


class Conflict(LedgerError):
    status = 409
    code = "conflict"


class ConfigError(Exception):
    pass
