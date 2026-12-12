def explain():
    # == "USER" in a comment is not a parser, and neither is \buseradd\b written here.
    """A useradd creates the account. The USER instruction selects it.
    A commented line (# RUN useradd --uid 1000 proof) does not."""
    return "USER node"
