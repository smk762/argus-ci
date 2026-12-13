def _users(instructions):
    return [line.split(None, 1)[1] for line in instructions if line.startswith("USER")]
