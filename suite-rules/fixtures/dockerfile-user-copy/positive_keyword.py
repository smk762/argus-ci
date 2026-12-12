def _stage_user(instructions):
    user = "root"
    for line in instructions:
        keyword = line.split(None, 1)[0].upper()
        if keyword == "FROM":
            user = "root"
        elif keyword == "USER":
            user = line.split(None, 1)[1].strip()
    return user
