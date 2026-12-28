# relative_to() still confines the path: the handler leaves or cannot catch ValueError, or the use is in the try or its else.
from pathlib import Path
from fastapi import FastAPI
app = FastAPI()
ROOT = Path("/srv")


@app.get("/a")
def as_from(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except ValueError as e:
        raise RuntimeError("x") from e
    return open(p)


@app.get("/a2")
def two_handlers_leave(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except ValueError:
        raise RuntimeError("x") from None
    except OSError as e:
        return None
    return open(p)


@app.get("/a3")
def other_handler(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except KeyError:
        pass
    return open(p)  # KeyError does not catch it


@app.get("/a4")
def mixed_handlers(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except ValueError:
        raise
    except KeyError:
        pass
    return open(p)


@app.get("/d")
def in_loop(names: str):
    for name in names:
        p = ROOT / name
        try:
            p.resolve().relative_to(ROOT)
        except ValueError:
            continue
        open(p)


@app.get("/e")
def use_inside(name: str, log):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
        return open(p)
    except ValueError:
        log("x")


@app.get("/e2")
def use_inside_resolved(name: str, log):
    p = (ROOT / name).resolve()
    try:
        rel = p.relative_to(ROOT)
        return open(p), rel
    except ValueError:
        log("x")


@app.get("/f")
def in_else(name: str, log):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    except ValueError:
        log("x")
    else:
        return open(p)


@app.get("/g")
def no_try(name: str):
    p = ROOT / name
    p.resolve().relative_to(ROOT)
    return open(p)


@app.get("/h")
def in_finally(name: str):
    p = ROOT / name
    try:
        p.resolve().relative_to(ROOT)
    finally:
        print("x")
    return open(p)
