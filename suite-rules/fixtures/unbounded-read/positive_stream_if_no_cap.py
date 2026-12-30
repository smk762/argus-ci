from fastapi import FastAPI, Request

app = FastAPI()


@app.post("/empty")
async def stops_on_empty(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if not chunk:
            break
        data += chunk
    return len(data)


@app.post("/logs")
async def only_logs(request: Request, log):
    data = bytearray()
    async for chunk in request.stream():
        if log.enabled:
            log.debug("chunk")
        data += chunk
    return len(data)


@app.post("/eof-eq")
async def stops_on_eof_eq(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if chunk == b"":
            break
        data += chunk
    return len(data)


@app.post("/prefix-break")
async def stops_on_prefix(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if chunk.startswith(b"--"):
            break
        data += chunk
    return len(data)


@app.post("/size-only-logs")
async def size_comparison_only_logs(request: Request, log):
    data, total = bytearray(), 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > 1024:
            log.warning("big")
        data += chunk
    return len(data)


@app.post("/len-resets")
async def len_comparison_no_exit(request: Request, log):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) > 1024:
            log.warning("big")
        data += chunk
    return len(data)


@app.post("/unrelated-cmp")
async def unrelated_comparison_raise(request: Request, hdr: str):
    data = bytearray()
    async for chunk in request.stream():
        if int(hdr) < 0:
            raise ValueError("bad header")
        data += chunk
    return len(data)


@app.post("/unrelated-len")
async def unrelated_len_raise(request: Request, header: str):
    data = bytearray()
    async for chunk in request.stream():
        if len(header) > 10:
            raise ValueError("header too long")
        data += chunk
    return len(data)
