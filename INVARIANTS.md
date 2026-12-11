# Invariants

Rows a check enforces. The root CLAUDE.md keeps judgment calls and known gaps.

## Must never happen

| Never | Enforced by |
|---|---|
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
