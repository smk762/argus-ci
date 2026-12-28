import starlette.middleware.base
from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware

app = FastAPI()


@app.middleware("http")
async def guard(request, call_next):
    return await call_next(request)


def late(server):
    from starlette.middleware.base import BaseHTTPMiddleware as Base
    server.middleware("http")(guard)
    return Base, BaseHTTPMiddleware, starlette.middleware.base
