# Groundscope

Qt desktop app for coffee grind particle-size analysis, built around two modes: a **Session** cockpit that auto-analyzes each shot as you dial in a grind (drop an image or point it at a watch folder) and charts it against a target distribution, and a **Library** for browsing grinder → burr set → session → run history with PSD and trend charts. Groundscope imports images, detects particles, measures grind sizes, and stores the full history in a local database.

**Originally by:** Jonathan Gagné, MIT 2018
**Fork purpose:** Groundscope Qt desktop modernization

## Setup

The project is developed with [uv](https://docs.astral.sh/uv/) (`uv.lock` is committed; CI
and the packaging scripts use it):

```bash
uv sync --extra dev
```

Plain pip works too:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Requires Python 3.10+.

## Running

```bash
uv run groundscope
```

(or just `groundscope` in an activated venv)

## Testing

```bash
QT_QPA_PLATFORM=offscreen uv run --extra dev pytest -q
uv run --extra dev ruff check .
```

`QT_QPA_PLATFORM=offscreen` keeps the Qt tests headless — without it they can open real
windows on macOS.

## Modernization Status

| Phase | Description | Status |
|-------|-------------|--------|
| 0 | Project infrastructure (`pyproject.toml`, `.gitignore`, `tests/`) | Done |
| 1 | Comprehensive test suite | Done |
| 2 | Code cleanup (pdb removal, bare excepts, wildcard imports, mutation bug) | Done |
| 3 | Module restructuring (extract analysis, io, ui modules) | Done |
| 4 | Python 3.10+ modernization (deprecated APIs, type hints) | Done |
| 5 | CI/CD pipeline (GitHub Actions) | Done |
| 6 | Qt app foundation and UX modernization | Done |
| G | Groundscope branding, polish, and cutover | Done |

See `IMPLEMENTATION_PLAN.md` and `GROUNDSCOPE_PLAN.md` for roadmap history, and
`BACKLOG.md` for outstanding items and how to resume work.

## Project Structure

```
groundscope/                # Core analysis, persistence, and Qt desktop app
tests/                      # Regression, Qt, and packaging tests
packaging/                  # macOS .app build: PyInstaller spec, icon generator, smoke check
docs/                       # Design specs and implementation plans
pyproject.toml              # Build config, dependencies, tool settings
```

## Dependencies

- numpy, scipy — numerical computations
- matplotlib — plotting
- Pillow (PIL) — image processing
- pandas — data I/O
- SQLAlchemy — collection history database (SQLite)
- platformdirs — per-user app-data location
- PySide6 — Qt desktop UI

## Packaging

To build a macOS `.app` (ad-hoc signed; not Developer ID signed, not notarized), see
[`packaging/README.md`](packaging/README.md).

## License

MIT License. See `LICENSE` file.
