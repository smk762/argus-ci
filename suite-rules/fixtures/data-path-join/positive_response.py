import os

import httpx


# A name in a response body becomes the file written.
def download(client: httpx.Client, out_dir: str) -> None:
    listing = client.get("https://example.invalid/items", timeout=10).json()
    for item in listing["items"]:
        with open(os.path.join(out_dir, item["name"]), "wb") as fh:
            fh.write(client.get(item["url"], timeout=10).content)
