from argus_cortex.server import BodyCap, HostGuard, WriteGuard
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

app = FastAPI()
app.add_middleware(CORSMiddleware)
app.add_middleware(WriteGuard)
app.add_middleware(HostGuard)
app.add_middleware(BodyCap)


class Timing:
    """A plain ASGI middleware passes the stream through."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        await self.app(scope, receive, send)


@app.middleware("http")  # nosemgrep: http-middleware no route here streams
async def allowed(request, call_next):
    return await call_next(request)
