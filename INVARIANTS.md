# Invariants

Rows a check enforces. The root CLAUDE.md keeps judgment calls and known gaps.

## Must never happen

| Never | Enforced by |
|---|---|
| A compose service publishes a port off loopback, uses the host network, or has a `ports:` value the check cannot read | `suite-rules` `compose-loopback` (`suite-rules/compose_ports.py`) |
| `AGENTS.md` or `.cursor/rules/agent-coding-packs.mdc` is at the repo root and `.github/CODEOWNERS` does not assign it an owner | `suite-rules` `agent-instruction-owners` (`suite-rules/codeowners_stubs.py`) |
| A library module imports `cli`, `server` or `__main__`, or `.importlinter`'s `entrypoints-on-top` contract names a missing entry point or omits a public module | `suite-rules` `entrypoints-on-top` (`suite-rules/entrypoints.py`) |
