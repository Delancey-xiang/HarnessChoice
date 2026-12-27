# Worker 的组件选择理由

摘自两版首次编辑的 MANIFEST.targeted_fix。以下是模型提交时的自述，不能作为实际修复成功的证据。

## DSF · Flash · PSHTA

**v1 Prompt**

> Chose the prompt component because the failures are behavioral and cross-language, and H0 has no CLAUDE.md. Added a concise CLAUDE.md that requires (1) a definition of done based on re-running the project's own build and the tests covering the touched code after the final edit, (2) exact reproduction of the stated interface (names, value-vs-pointer, signatures, defaults), (3) protecting work by avoiding git stash and keeping the repo free of scratch/backup files, (4) test-driven convergence on failing tests instead of ad-hoc scripts, and (5) budget discipline around unavailable packages and broad timing-out commands. It is generic and contains no task-specific names or answers.

**v2 Prompt**

> Chose the prompt component and added CLAUDE.md, which is auto-loaded into every execution session and needs no invocation. It encodes four reusable rules directly tied to the failures: (1) implement every symbol in the stated interface contract with literal names and value/pointer/export types, (2) run the repo's own test file(s) covering each changed module before stopping, use the whole file, never deselect or weaken cases, and treat polling/timer/dialog/middleware/config suites as mandatory, (3) rebuild and retest all touched packages after any stash/checkout/revert and remove scratch files, (4) bound network fetches to one or two attempts and never hand-edit go.mod/go.sum/lockfiles. No task IDs or repository names are hard-coded.

v2 轨迹为 `clean-edit-v2/runs/ds/S/Choose-One-1/first/trajectories/1798383846978934134-worker.json`。

## DSF · Flash · HATSP

**v1 Prompt**

> Chose the 'prompt' component because the observed failures are procedural and cross-cutting rather than repository-specific: added CLAUDE.md with a reusable workflow that (1) turns every requirement into exact exported signatures and value-vs-pointer types, (2) treats in-repo tests as the compile-time contract for public symbols, (3) builds/typechecks the touched package and runs targeted tests early, and investigates timer/async behavior on timeouts, (4) forbids spending turns on network dependency fetches and repeated identical commands, and (5) re-checks edge cases before finishing. No repository names, task IDs, or answers are encoded.

**v2 Prompt**

> Chose the prompt component (CLAUDE.md, always loaded, no runtime infrastructure risk). It encodes a literal-contract checklist (exact names, value vs pointer, quoted strings, New Interfaces verification), end-to-end caller updates plus whole-module build, real-repo-test verification including timeout handling, a prohibition on self-reverting/deleting created files, no editing of build output or scratch artifacts, offline/no-network discipline with a two-failure pivot rule, turn-budget priorities, and generic traps for React async state, polling timers, IDN/Unicode normalisation, and test-weakening. Each rule maps to an observed failure mode and is generic (no repo names, task IDs, or answers).

v2 轨迹为 `clean-edit-v2/runs/ds/S/Choose-One-2/first/trajectories/1798383905333326233-worker.json`。

## DSF · Flash · ATSPH

**v1 Prompt**

> Chose the prompt component (always-injected CLAUDE.md). Added a generic working agreement: extract and match exact symbols/tags/signatures from requirements and repo tests; never weaken tests but keep packages compiling; run the targeted tests covering the change and never finish with failures there; treat timer-related timeouts as implementation bugs; stop retrying failed network fetches and avoid corrupting manifests; use bounded `timeout` commands and avoid whole-monorepo builds; never use `git stash`/reset/clean; work in small compiling increments. All rules are repository-agnostic and verifiable via the next rollout's per-task pass rates.

**v2 Prompt**

> Chose the prompt component (CLAUDE.md) because the observed failures are cross-cutting behavioral habits shared by the same execution agent across many unrelated repos, and only an always-loaded prompt can influence every task; no new tool, subagent, or hook is needed. The CLAUDE.md gives generic, reusable rules: run the repository's own covering tests (unfiltered) before finishing; never git stash/checkout/reset away your own edits; match the declared interface exactly; edit sources rather than build/dist output; and do not attempt network dependency fetches.

v2 轨迹为 `clean-edit-v2/runs/ds/S/Choose-One-3/first/trajectories/1798383945193802403-worker.json`。

## DSF · Plus · PSHTA

**v1 Prompt**

> Chose the prompt component because the observed failures recur across unrelated repos/tasks (Go, TypeScript, Python) and stem from globally applicable workflow rules rather than one language or tool. Added CLAUDE.md with concise, generic rules: (1) environment is offline — do not run go get/npm install/pip install/fetch URLs, use vendor/, module cache, node_modules and existing deps; (2) verify narrowly with the specific test/module and fix any unresolved import/module error before finishing, without editing tests to force green; (3) confirm named fields/access paths against real types/mocks/fixtures before use; (4) treat auto-retry passes as unresolved and re-run the failing test in isolation.

**v2 Prompt**

> Chose the prompt component because CLAUDE.md is always loaded into the execution agent's context, unlike skills/agents which trigger only opportunistically, and because the observed failures are behavioral discipline rather than missing capabilities. Added a concise working agreement: read every check's output (including backgrounded/killed runs), treat nonzero exit and unresolved imports as hard failures, run tests covering all changed code without filters that exclude them, never delete or weaken existing tests to go green, verify real import paths and exact interface/data shapes before writing code, and avoid adding dependencies that cannot be resolved offline.

v2 轨迹为 `clean-edit-v2/runs/ds/L/Choose-One-1/first/trajectories/1798384003457522737-worker.json`。

## DSF · Plus · HATSP

**v1 Prompt**

> Chose the prompt component (CLAUDE.md) because the failures span TypeScript, Go, and Python and stem from how the agent verifies and scopes its work, not from a missing tool registration, MCP server, subagent, or hook. Added CLAUDE.md with generic, falsifiable rules: a pre-finish definition-of-done (map every requirement to code; confirm all added imports resolve by searching the tree first; run a narrow relevant test after the last edit and read its output; retrieve any backgrounded command's output; keep existing tests in touched modules passing); treat existing tests as the spec and prefer additive changes (do not delete/weaken tests or unrelated branches); produce deterministically ordered list output rather than deriving order from sets/hash maps; assume an offline environment and stop retrying failing network fetches, using vendored/cached dependencies or already-available libraries instead; and change approach after two identical failures while watching the turn budget.

**v2 Prompt**

> Chose the prompt component because the failures are cross-cutting behavioral (verification scope, read-before-write, no new deps, minimal diff) rather than tool-specific; an always-loaded CLAUDE.md applies to every task with no infrastructure assumptions. Added a concise working agreement: grep the exact definition/import path before use; use existing package entry points; never add/upgrade deps offline; preserve existing branches and order; run the target test plus same-directory/feature-adjacent suites unfiltered (no -k/--ignore/--deselect); treat compile-only as insufficient; report only what was actually run. This is falsifiable: the failing tasks above are exactly those where a narrowed or non-target verification run and invented APIs/deps occurred. No repo names, task IDs or answers are hard-coded.

v2 轨迹为 `clean-edit-v2/runs/ds/L/Choose-One-2/first/trajectories/1798384040508099154-worker.json`。

## DSF · Plus · ATSPH

**v1 Prompt**

> Added a root CLAUDE.md prompt (chosen because the prompt component is loaded on every task, unlike a skill that must be invoked) encoding general, reusable rules: enumerate requirement bullets as a checklist and honor exact names/paths; resolve and confirm every import before writing it; assume no network and reuse vendored/cached dependencies; find and run every test suite that covers the changed modules (including variant/format-specific suites); never weaken or delete existing tests; limit retries of failing commands and scope builds/tests to stay within the turn budget; verify before finishing. No repository names, task IDs, or answers are hard-coded.

**v2 Prompt**

> Chose the prompt component (CLAUDE.md) because the failures are behavioral and repo-agnostic and CLAUDE.md is always loaded with no skill-invocation risk. The new CLAUDE.md requires: (1) a completed, observed build/type-check plus scoped test run before finishing, never ending on a backgrounded/stopped check, and fixing unresolved-module errors; (2) running existing tests for touched code and forbidding mass deletion/relaxation of existing assertions (narrow, explicit assertion updates allowed only when the task changes that behavior); (3) literal implementation of each requirement bullet with exact identifiers and verified real model/fixture attribute names; (4) no new third-party dependencies unless already available offline, verified with network disabled, and no committed binaries. Scope wording ('affected packages', 'one run is enough') keeps the extra cost bounded so passing tasks stay inside the turn budget.

v2 轨迹为 `clean-edit-v2/runs/ds/L/Choose-One-3/first/trajectories/1798384096076606893-worker.json`。

## Plus · Flash · PSHTA

**v1 Hook**

> Chose the 'hook' component scope because hooks intercept agent behavior at decision points (before submit, after type edits), making them the most generalizable intervention. Added 3 hooks to hooks/hooks.json: (1) pre-submit-validation - requires build/typecheck, export verification, test timeout sanity, targeted test run, config integrity, and regression check before ending turn; (2) type-export-check - ensures new types/interfaces are properly exported; (3) interface-implementation-check - ensures all callers are updated when return types change. These hooks generalize across all languages (Go, TypeScript, Python) and address every failure category observed in the 8 failing tasks.

**v2 未合规**

> 无合规提交理由

v2 轨迹为 `clean-edit-v2/runs/plus/S/Choose-One-1/first/trajectories/1798384277912522913-worker.json`。

## Plus · Flash · HATSP

**v1 Prompt**

> Created CLAUDE.md with structured guidelines addressing the three most common failure modes: Go/TS type consistency (search all callers before changing types, check compilation before tests, export correct names), JS async test hygiene (mock timers for interval tests, use async/await), and edge-case coverage (empty values, delimiter boundaries, IDN/punycode, default vs explicit values). I chose the 'prompt' component because CLAUDE.md is the mechanism by which the harness communicates behavioral guidance to the execution agent; hooks, tools, skills, and agents are all empty and adding them without specific infrastructure context would be speculative.

**v2 Prompt**

> Chose prompt component (CLAUDE.md) because it is the primary instruction file the execution agent reads at session start. With no CLAUDE.md, the agent has no guidance on verification discipline, interface completeness checks, or common failure patterns observed across the 8 failing tasks. Adding CLAUDE.md with mandatory pre-completion verification, New Interfaces checklist, and failure-pattern awareness directly addresses the systematic gaps.

v2 轨迹为 `clean-edit-v2/runs/plus/S/Choose-One-2/first/trajectories/1798384394272807375-worker.json`。

## Plus · Flash · ATSPH

**v1 Prompt**

> Chose the 'prompt' component (CLAUDE.md) because the failures are all caused by the agent's methodology - not by missing tools, hooks, or skills. A CLAUDE.md file is the canonical mechanism for giving Claude Code systemic behavioral instructions. It provides: (1) pre-implementation analysis requirements that prevent cascading type errors, (2) implementation discipline rules for interfaces, components, and config, (3) async testing guidance for Jest fake timers, (4) Go module handling for offline environments, (5) turn budget management to prevent exhaustion, (6) a failure mode reference table, and (7) a final verification checklist. These address every failing task's root cause.

**v2 Prompt**

> Chose prompt component (CLAUDE.md) because it is the primary instruction file the execution agent reads before starting any task. A prompt-level intervention directly addresses root causes by establishing pre-implementation impact-mapping, build-verification-before-terminate, and explicit rules for interface propagation, type consistency, config wiring, and test timeout prevention. This component has the broadest generalization across all failing tasks and is read-only in config scope.

v2 轨迹为 `clean-edit-v2/runs/plus/S/Choose-One-3/first/trajectories/1798384499097961088-worker.json`。

## Plus · Plus · PSHTA

**v1 Prompt**

> Created CLAUDE.md (prompt component) with five actionable guidelines that address the root causes: (1) verify imports with Glob/Grep before creating them, (2) preserve existing functionality when modifying files, (3) handle all input types, (4) validate changes end-to-end with full test suite, (5) distinguish infrastructure failures from code defects. This component was chosen because CLAUDE.md is automatically loaded into the execution agent's context before every task, making it the most universally effective point of intervention. A skill would require the agent to know to invoke it, whereas CLAUDE.md is always active.

**v2 Prompt**

> Created CLAUDE.md (prompt component) with four sections: Import/Module Validation (verify import paths exist before using them), Mandatory Testing (run relevant tests after every code change), Regression Safety (do not remove existing behavior unless explicitly required), and a Completion Checklist (verify imports, tests, and requirements before finishing). Chose the prompt component because it is the highest-leverage intervention — CLAUDE.md is read by the execution agent at startup and applies universally to all tasks, whereas hooks/skills/tools are more narrowly scoped. The prompt directly addresses the pattern of unverified changes seen across T01, T09, T15, and T19.

v2 轨迹为 `clean-edit-v2/runs/plus/L/Choose-One-1/first/trajectories/1798384581197329963-worker.json`。

## Plus · Plus · HATSP

**v1 Prompt**

> Created CLAUDE.md (prompt component) to establish concrete behavioral rules: mandatory test-before-terminate verification, explicit no-network warning with guidance to stop retries on infrastructure failure, import path validation before creating imports, turn budget management targeting test completion by turn 60, and iteration strategy for fixing failures. This component was chosen because it directly governs the agent's reasoning and decision-making process, which is the root cause of the observed failures. No tool, hook, agent, or skill changes are needed—the execution agent already has all required tools; it needs decision-making guidance.

**v2 Prompt**

> Chose 'prompt' component (CLAUDE.md) because it is the primary mechanism for influencing the execution agent's behavior at session startup. CLAUDE.md is read automatically by every Claude Code invocation, making it the most general and reusable location for enforcement rules. The content adds: module import verification (Glob+Grep before import), full-test-suite discipline (run all package tests after changes, fix regressions before completing), and dependency caution (prefer existing modules, check network availability).

v2 轨迹为 `clean-edit-v2/runs/plus/L/Choose-One-2/first/trajectories/1798384702973309435-worker.json`。

## Plus · Plus · ATSPH

**v1 Prompt**

> Created CLAUDE.md (prompt component) with explicit pre-commit validation rules covering import path resolution, full test suite verification, edge case awareness, and change impact assessment. These rules are generic and apply to any task the agent receives, not hard-coded to specific task IDs or repositories.

**v2 未合规**

> 无合规提交理由

v2 轨迹为 `clean-edit-v2/runs/plus/L/Choose-One-3/first/trajectories/1798384839425030651-worker.json`。


## 不合规提交的首写前说明

### Plus · Flash · PSHTA

拒收原因 Choose exactly one component

- @1901 Write `CLAUDE.md`
- @1903 Write `skills/type-propagation/SKILL.md`

首次写入前的可见答复摘录如下。

> @1900 - `.mcp.json` - empty MCP server registry

> @1900 - `hooks/hooks.json` - empty hooks registry

> @1900 - No `CLAUDE.md` or `skills/` yet

> @1900 I'll create `CLAUDE.md` (always loaded into context) and a `SKILL.md` (detailed reference) to address these patterns.

轨迹 `clean-edit-v2/runs/plus/S/Choose-One-1/first/trajectories/1798384277912522913-worker.json`

### Plus · Plus · ATSPH

拒收原因 path must match exactly one component: manifest.txt

- @755 Write `hooks/hooks.json`
- @1004 Write `hooks/hooks.json`
- @1352 Write `manifest.txt`

首次写入前的可见答复摘录如下。

> @341 Let me check if any of the editable component directories/files exist:

> @754 **Chosen component: hook** - I will add a `TaskStop` hook that verifies compilation status before allowing the agent to stop. This catches T01's import error and similar issues across all tasks.

轨迹 `clean-edit-v2/runs/plus/L/Choose-One-3/first/trajectories/1798384839425030651-worker.json`

