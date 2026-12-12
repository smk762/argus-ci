# Invariants

Rows a check enforces. The root CLAUDE.md keeps judgment calls and known gaps.

## Must never happen

| Never | Enforced by |
|---|---|
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
| A Dockerfile's final stage runs as root, or as a named user that stage never creates | `suite-check.yml` `dockerfile-user` (`scripts/check_dockerfile_user.py`), warn-first |
| A test file reimplements the Dockerfile `USER` / `useradd` parser | `suite-rules` `dockerfile-user-copy` (`suite-rules/dockerfile_user_copy.py`) |
