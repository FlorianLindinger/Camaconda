# Agent instructions

Where a repository documents its own conventions (for example in CONTRIBUTING.md, or the entry format of a maintained, non-empty CHANGELOG.md), those take precedence over these defaults. To learn a changelog's format, read only its newest few entries, not the whole file. When rules conflict, preserving behavior wins over a clean diagnostic run.

## Scope and safety

- Limit changes and checks to the requested scope. Do not modify unrelated files or make unrelated cleanups.
- Treat notebooks as out of scope unless they are explicitly named.
- Do not revert, stage, or commit changes you did not make.
- Preserve each file's encoding and line endings.
- Keep temporary artifacts temporary. Put disposable scripts, previews, snapshots, and test logs in the project's `tmp/` folder when it exists and Git ignores its contents (check with `git check-ignore`); otherwise use the system temporary directory. Keep them only if the user asks.
- Tests that create files write them to pytest's `tmp_path` (or `tempfile`), never into the repository.
- If a request is ambiguous or contradicts itself, take the most likely reading, state the assumption and how to reverse it, and proceed.

## Environment

- Use the project's Python environment. If a tool is missing there, look for an existing installation, such as one bundled with an editor extension, before reporting it as missing.
- Do not install dependencies into the project or global environment, and do not weaken checker settings.
- If the project has no environment, or a check needs a different Python version (for example, a failing CI matrix entry), create a throwaway virtual environment in the system temporary directory.

## Code

- Target the Python versions specified in the project's configuration. If none are specified, keep existing compatibility code.
- Follow the project's linter, formatter, and type-checker configuration (for example Ruff, Pyrefly, or mypy). If the project configures none, use Ruff's defaults and Pyrefly's `default` preset where they are available.
- Preserve runtime behavior, public APIs, numerical results, and return types (for example scalar versus array results) unless explicitly requested otherwise.
- Prefer small, direct changes. Reuse existing helpers; introduce abstractions only when they reduce meaningful duplication or complexity. Avoid speculative features.
- Module layout: public functions and classes come first. Private helpers (names starting with `_`) that are only used within that module go at the bottom, below a `# --- Private helpers ---` comment. Exception: anything needed while the module is imported (decorators, base classes, default argument values, module-level constants built from a helper) must be defined before its first use. Apply this to new and modified code; do not reorder untouched code just to comply.
- Prefer `pathlib.Path` in new or already-modified code. Keep accepting `str` paths where public APIs do today.
- Fix genuine problems using accurate annotations where needed. Do not add `Any`, casts, ignores, or `noqa` comments solely to silence diagnostics.
- Use `@overload` only when distinct input types materially change the return type and a simpler annotation cannot express the relationship.
- If a fix requires uncertain behavior changes or disproportionate complexity, leave it unchanged and explain the remaining diagnostic.

## Verification

- For diagnostic fixes, run the relevant checks before and after editing, on the scope the project documents. Report findings outside that scope as pre-existing instead of fixing them.
- Keep verification proportional to the change. For presentation-only edits (formatting, labels, styling), run focused tests for the affected output and one representative rendering when useful. Run broader suites only when calculations, shared behavior, or a failure justify them. Do not repeat checks unless a later change affects what they verify.
- When a CI job fails, reproduce it with that job's interpreter and the dependency versions it resolves before changing code; the cause is often a dependency version rather than the Python version.
- When fixing a bug, add a regression test where the project keeps its tests. Check existing tests first and extend the closest relevant one where practical. Avoid tests that merely repeat the implementation.
- Review the final diff for unintended changes before finishing.

## Documentation

- Use the docstring style the project already uses or configures (for example Ruff's `pydocstyle` convention); otherwise use NumPy style. In any style, keep parameters easy to scan near the top:
  1. A one-line summary (at most about 80 characters).
  2. Optionally, at most three lines on what the function is for.
  3. A parameter section (`Parameters` in NumPy style, `Args:` in Google style) with one entry per parameter: the name on its own line (add the type only if it is not annotated), then one short line saying what it does and its default effect. Use a second line only for a constraint the caller must know (units, valid range, required pairing).
  4. `Returns` and `Raises` sections when they are not obvious from the signature.
  5. Anything longer (algorithm details, edge cases, layout descriptions) goes in a final notes section (`Notes` in NumPy style), kept to the few points a caller needs. Implementation details belong in comments next to the code, not in the docstring.
- Keep docstrings short: aim for 30 lines or fewer for public functions. Do not record history ("previously", "no longer", "now") in docstrings; that belongs in the changelog.
- Add comments only where they add information beyond the code: non-obvious logic, assumptions, constraints, and pitfalls. Explain why rather than restating what.
- Keep existing documentation accurate when modifying code. Bring a docstring up to this convention when you substantially change that function; do not rewrite untouched docstrings unless asked.

## Reporting

- Keep completion reports proportional: what changed, relevant verification, and unresolved issues.
- Report only checks that actually ran, with the exact checker configuration. Distinguish existing failures from new ones, and code problems from missing dependencies.

## Local changelog

- After completing a task that changed files, append one concise, dated entry to `AGENT_CHANGELOG.local.md` in the repository root. Do not create an entry when no files were changed.
- Summarize modified files, significant changes, checks performed, results, and unresolved issues. Preserve previous entries and avoid unnecessary detail. Append without reading the existing entries; read them only when asked about past work.
- Keep this file local. In a Git repository, ensure it is excluded through `.git/info/exclude`, without modifying the project's `.gitignore`.
