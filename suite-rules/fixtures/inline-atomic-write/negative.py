import os
import subprocess

from argus_cortex.fs import write_atomic


def through_cortex(path, text):
    write_atomic(path, text)


def rendered(path, image):  # another library writes the file: write_atomic takes data in hand
    part = path.with_suffix(".part.png")
    image.save(part)
    os.replace(part, path)


def encoded(path, src):
    part = path.with_suffix(".part.mp4")
    subprocess.run(["ffmpeg", "-i", str(src), str(part)], check=True, timeout=60)
    part.replace(path)


def moved(src, dst, note):  # what is written is not what is moved
    note.write_text("moved")
    os.replace(src, dst)


def text_replace(path, body):
    path.write_text(body)
    return body.replace("a", "b")


def kept(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)  # nosemgrep: inline-atomic-write runs in an image without argus-cortex
