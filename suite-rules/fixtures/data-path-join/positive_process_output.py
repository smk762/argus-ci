import os
import subprocess


# Paths printed by a process are joined under the tree and deleted.
def clean(tree: str) -> None:
    listed = subprocess.run(["git", "status", "--porcelain"], cwd=tree, capture_output=True, text=True)
    for line in listed.stdout.splitlines():
        os.unlink(os.path.join(tree, line.split(maxsplit=1)[-1]))


def clean_checked(tree: str) -> None:
    out = subprocess.check_output(["git", "ls-files", "--others"], cwd=tree, text=True)
    for name in out.splitlines():
        os.remove(tree + "/" + name)
