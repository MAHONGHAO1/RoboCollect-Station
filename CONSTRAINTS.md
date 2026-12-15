# RoboCollect Station Quality Constraints

Last reviewed: 2026-12-15

## Floor (always enforced — never weaken to make a change pass)

- No new suppression comments (`# noqa`, `# type: ignore`, `@ts-ignore`, `eslint-disable`) unless recorded in the Exceptions table below with an owner and expiry.
- No hardcoded user home paths (`C:\Users\`, `/Users/`, `/home/`) in `robocollect/` or `tests/`.
- No company/proprietary format terms or internal network addresses (`scripts/check_clean_room.py` must return 0 hits).
- No skipped or deleted tests without an explicit reason in the commit message.
- Read-only `GET` API routes must never synchronously probe hardware or mutate session state.

## Enforced With Numbers

| Dimension | Rule | Checked By | Runs At |
| --- | --- | --- | --- |
| Python Lint & Complexity | Zero errors (`E,F,W,I,B,UP,SIM,C901`, `max-complexity <= 10`) | `uv run --locked --extra all ruff check .` | every edit, CI |
| Python Types | Zero type errors (`disallow_untyped_defs = true`) | `uv run --locked --extra all mypy robocollect scripts` | every edit, CI |
| Python Dead Code | Zero unused symbols (`--min-confidence 80`) | `uv run --locked --extra all vulture robocollect scripts --min-confidence 80` | task end, CI |
| Architecture Guardrails | Prod modules <= 300 lines, acyclic layers, version lock, zero personal paths | `uv run --locked --extra all pytest tests/test_architecture_constraints.py` | every edit, CI |
| Clean-Room Hygiene | Zero proprietary/company keyword hits | `uv run --locked python scripts/check_clean_room.py` | task end, CI |
| Backend Coverage | Total line coverage >= 85% | `uv run --locked --extra all pytest --cov=robocollect --cov-fail-under=85` | task end, CI |
| Chaos Reliability | 6/6 deterministic fault-injection scenarios pass | `uv run --locked --extra all robocollect verify-chaos --json` | task end, CI |
| Frontend Types & Dead Code | Zero TS errors, zero Knip unused exports/files | `cd frontend && npx tsc --noEmit && npm run check:dead` | every edit, CI |
| Frontend Coverage | Statements, functions, lines >= 80% | `cd frontend && npm run test:coverage` | task end, CI |
| Live Browser E2E | Zero-mock Playwright against live FastAPI with 0 console errors | `cd frontend && npm run test:e2e` | task end, CI |

## Exceptions

| ID | Rule | Path | Reason | Owner | Expires |
| --- | --- | --- | --- | --- | --- |
| — | None active | — | — | — | — |
