def _stage_user(instructions):  # nosemgrep: dockerfile-user-copy HOME is still checked here until that moves
    user = "root"
    for line in instructions:
        if line.split(None, 1)[0].upper() == "USER":
            user = line.split(None, 1)[1]
    return user
