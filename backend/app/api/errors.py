from pydantic import BaseModel


class ErrorInfo(BaseModel):
    code: str
    message: str
    details: list[dict[str, str | int]]


class ErrorEnvelope(BaseModel):
    error: ErrorInfo
    request_id: str


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
        *,
        details: list[dict[str, str | int]] | None = None,
    ):
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers
        self.details = details
