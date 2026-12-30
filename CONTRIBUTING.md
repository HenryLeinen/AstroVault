# Contributing to AstroVault

AstroVault is a single-user application for Linux, Windows and macOS. Keep changes focused and include validation of the affected behavior.

## Local development

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m unittest discover -s tests -v
```

Node.js is needed only for frontend checks:

```bash
for test_file in tests/test_*.cjs; do
    node "$test_file"
done
```

Start the application with `bash start.sh`. Use a separate development database when experimenting:

```bash
bash start.sh --db /tmp/astrovault-development.sqlite3
```

To build and verify a distribution, use a clean `dist` directory:

```bash
.venv/bin/python -m pip wheel --no-deps --wheel-dir dist .
.venv/bin/python tools/check_distribution.py dist
```

## Data and measurement conventions

- Original acquisitions and processed files are read in place. Do not add automatic source-file mutations to scanning, previews or review tasks.
- Missing metadata stays unknown. Preserve metric units and provenance; do not silently convert HFR to FWHM, pixels to arcseconds, or unknown exposure to measured zero.
- Acquisition summaries count valid raw lights. Processing outputs and calibration masters must not increase acquisition exposure.
- Distinguish proposed associations from confirmed processing/calibration lineage. Catalog designation matches are not verified sky footprints.
- Preserve catalog IDs, assignments, saved covers and task history during database upgrades.
- Prefer synthetic test headers and images. Personal archives, databases, thumbnails and local configuration do not belong in the repository.

## Pull requests

Describe the concrete problem, the resulting behavior and relevant test results. Include any new format or metadata assumptions. For UI changes, check the affected flow in a browser as well as any pure model tests.

GitHub Actions runs the Python suite, all JavaScript checks and a wheel-content check on Linux with Python 3.11 and 3.12. A second workflow runs the Python suite on Windows and macOS and installs, starts, updates and removes AstroVault on all three systems (`python tools/check_installer.py <empty folder>` does the same by hand). Local validation currently uses Python 3.12; the hosted matrix is verified only once it has run on GitHub.

AstroVault is licensed under the [GPL-3.0](LICENSE). By contributing, you agree that your contribution is distributed under the same license. See [licensing](docs/licensing.md) for the bundled data.
