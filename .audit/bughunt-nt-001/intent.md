# Compatibility check silently passes when git ls-tree of BASE workflows

## Night conductor remediation

Reviewed scripts/check_workflows.py, its tests, and a few workflow files within the turn budget. Found one error-path issue: the compatibility check fails open when listing BASE workflows fails. The rest of the repo was not reviewed.

### Finding
```json
{
  "category": "error-path",
  "file": "scripts/check_workflows.py",
  "line": 96,
  "symbol": "main",
  "severity": "LOW",
  "title": "Compatibility check silently passes when git ls-tree of BASE workflows fails",
  "call_path": [
    "main",
    "subprocess.run(git ls-tree)"
  ],
  "missing_evidence": "Not executed. By code reading, the returncode of ls-tree is never checked. If BASE has no .github/workflows directory, or ls-tree otherwise errors, stdout is empty and the loop is skipped. The script then reports 0 breaking changes and returns 0. Also .split() mishandles file names with whitespace."
}
```

### Agent work pack
- id: `pack-argus-ci-88ecc7089d` (look it up in the audit API's pack list)

Draft PR — do not auto-merge.

