import traceback
from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, status_code: int, message: str, code: str | None = None, extra: dict | None = None):
        self.status_code = status_code
        self.message = message
        self.code = code
        self.extra = extra or {}       # extra, non-secret fields for the client (e.g. a sign-in step)
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, msg: str = "Not found"):
        super().__init__(404, msg)


class ForbiddenError(AppError):
    def __init__(self, msg: str = "Forbidden"):
        super().__init__(403, msg)


class UnauthorizedError(AppError):
    def __init__(self, msg: str = "Unauthorized"):
        super().__init__(401, msg)


class BadRequestError(AppError):
    def __init__(self, msg: str = "Bad request"):
        super().__init__(400, msg)


class ConflictError(AppError):
    def __init__(self, msg: str = "Conflict"):
        super().__init__(409, msg)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    if exc.status_code == 403:
        # A signed-in user reached for something their role or scope doesn't allow
        # (user_id comes from the log context bound at authentication).
        from app.helper.Logger import logger
        logger.warning(
            "authz_denied",
            ip=request.client.host if request.client else None,
            path=request.url.path,
            method=request.method,
            code=exc.code,
        )
    content = {**getattr(exc, "extra", {}), "error": exc.message}
    if exc.code:
        content["code"] = exc.code
    return JSONResponse(status_code=exc.status_code, content=content)


async def integrity_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """A unique or foreign-key rule refused the write (e.g. an email still held by a deleted
    account). The database's message names columns and values, so it is never sent."""
    from app.helper.Logger import logger
    logger.warning("integrity_conflict", path=request.url.path, method=request.method)
    return JSONResponse(status_code=409, content={
        "error": "That conflicts with an existing record (for example, an email or username already in use).",
        "code": "CONFLICT",
    })


def _safe_traceback(exc: Exception) -> str:
    """Stack frames and exception type only.

    The exception message is left out on purpose: it often carries user data
    (SQL parameters, emails, tokens), and error_logs is visible to admins.
    """
    frames = "".join(traceback.format_tb(exc.__traceback__))
    return f"{frames}{type(exc).__module__}.{type(exc).__qualname__}"


async def _record_error_log(request: Request, exc: Exception, request_id: str) -> None:
    from app.controllers.AdminDbContext import AdminDbContext
    from app.helper.Database import get_session
    from app.helper.Logger import redact_text

    # Use the app's session provider (tests override it) with a fresh session,
    # since the request's own session may be mid-failure.
    provider = request.app.dependency_overrides.get(get_session, get_session)
    agen = provider()
    try:
        session = await agen.__anext__()
        await AdminDbContext(session).insert_error_log(
            path=request.url.path[:500],
            method=request.method[:10],
            status_code=500,
            message=f"{type(exc).__name__} (request {request_id})",
            traceback=redact_text(_safe_traceback(exc)),
        )
        await session.commit()
    finally:
        await agen.aclose()


async def unexpected_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the full error server-side; the client only gets a generic 500 and
    the request ID to quote to support."""
    import asyncio
    from app.helper.Logger import logger

    request_id = getattr(request.state, "request_id", None) or "unknown"
    logger.error(
        "unhandled_exception",
        path=request.url.path,
        method=request.method,
        error_type=type(exc).__name__,
        exc_info=exc,
    )
    try:
        await asyncio.wait_for(_record_error_log(request, exc, request_id), timeout=3)
    except Exception as log_exc:  # never let error logging mask the original failure
        logger.warning("error_log_write_failed", error=type(log_exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"error": "An unexpected error occurred", "request_id": request_id},
    )
