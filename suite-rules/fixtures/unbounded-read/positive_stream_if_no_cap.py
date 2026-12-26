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
