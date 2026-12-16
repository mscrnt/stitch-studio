"""One way to refuse a request: a code that the screens translate, and a sentence for everybody else."""
from fastapi import HTTPException


def fail(status: int, code: str, message: str, **extra):
    raise HTTPException(status_code=status, detail={"code": code, "message": message, **extra})
