# Co-Evolution Workflow

`cstack` stays minimal, generic, and safe for public hosting while evolving continuously alongside downstream Company-as-Code repositories.

## Loop

1. **Scan (local, read-only)**:
   ```bash
   cstack coevolve scan --source /path/to/downstream-repo --label repo-a
   ```
   Emits only opaque labels, capability booleans, and a structural fingerprint. No source text, secrets, emails, or file paths are exported.

2. **Drift report**:
   ```bash
   cstack coevolve drift --source /path/to/repo-a:repo-a --source /path/to/repo-b:repo-b --markdown
   ```
   Lists:
   - `covered`: capabilities present downstream and validated in `cstack`
   - `gaps`: new patterns appearing downstream that deserve a generic extraction PR
   - `unused`: `cstack` primitives not yet adopted downstream

3. **Conformance validation**:
   ```bash
   cstack conformance --pack minimal-saas
   cstack conformance --pack multi-factory-ops
   ```
   Executes 12 behavioral checks verifying that `cstack`'s minimal kernel, factories, L2L ladder, and dev workbench invariants pass against every reference pack.

4. **PR & semver release**:
   For each approved gap, open a scoped PR adding the minimal generic primitive + a new conformance check + bump `VERSION` and `CHANGELOG.md`.
