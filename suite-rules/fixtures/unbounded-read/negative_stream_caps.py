from fastapi import FastAPI, Request

app = FastAPI()
LIMIT = 1 << 20


@app.post("/counter")
async def counter(request: Request):
    data, n = bytearray(), 0
    async for chunk in request.stream():
        n += len(chunk)
        if n > LIMIT:
            raise ValueError
        data += chunk
    return len(data)


@app.post("/flipped")
async def flipped(request: Request):
    data, n = bytearray(), 0
    async for chunk in request.stream():
        n += len(chunk)
        if LIMIT < n:
            raise ValueError
        data += chunk
    return len(data)


@app.post("/helper")
async def helper(request: Request, cap):
    data = bytearray()
    async for chunk in request.stream():
        if cap.exceeded(chunk):
            raise ValueError
        data += chunk
    return len(data)
