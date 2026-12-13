def _installs(instructions):
    return [line for line in instructions if line.startswith("RUN") and "pip install" in line]
