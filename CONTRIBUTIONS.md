# Contributing to jonq

Thanks for your interest in helping with jonq! Here's how you can contribute:

## Quick Start

1. Fork the repo
2. Clone your fork: `git clone https://github.com/duriantaco/jonq.git`
3. Install for development: `pip install -e ".[dev]"`
4. Install hooks: `pre-commit install --install-hooks`
5. Install docs dependencies when editing docs: `pip install -r docs/requirements.txt`

## How to Contribute

### Reporting Bugs
- Check if the bug is already reported
- Include clear steps to reproduce
- Mention your environment (Python version, OS)

### Submitting Changes
1. Create a branch: `git switch -c fix-something`
2. Make your changes
3. Run tests: `pytest`
4. Build docs when documentation changed: `python -m sphinx -b html docs/source /tmp/jonq-docs`
5. Commit with a clear message
6. Push to your fork
7. Open a pull request

### Code Style
- Run `pre-commit run --all-files` before pushing
- Follow PEP 8 basics
- Include docstrings for functions and classes

## Testing
Install jq and the development dependencies. Run these checks from the repository root.

```bash
jq --version
python -m pytest -q tests
ruff check jonq tests
```

The unit tests include generated examples for edge cases. For an end-to-end
check, run the CLI on a real package inventory as CI does.

```bash
workdir=$(mktemp -d)
python -m pip inspect --local > "$workdir/installed.json"
python tests/check_real_data.py pip "$workdir/installed.json"
```

The checker calculates the expected rows from the export with Python's
standard library. It checks exit status, stderr, every value, JSON types and
row order. Keep the input and its printed SHA-256 for comparisons.

For a GitHub pull request export, use a JSON array of pull requests with
`user`, `id`, `created_at` and `merged_at`. On macOS with a Homebrew package
cache, the catalog check expands every executable and reads mixed license
formats in batch and streaming modes. It also truncates a temporary copy
to check that a failed read leaves an existing export intact.

```bash
python tests/check_real_data.py pulls /path/to/pulls.json
python tests/check_real_data.py packages /path/to/packages.arm64_sequoia.jws.json
```

Keep local exports outside the repository.

For a query fix, add a small example with an exact expected result. Include a
case that should match and one that should be excluded. Run the same tests
against the base revision and the change with the same Python and jq versions.
For invalid input, check the error and confirm that the CLI prints no partial
results to stdout.

## Documentation
Keep `README.md`, `USAGE.md`, `SYNTAX.md`, and the Sphinx docs in `docs/source/`
in sync when changing CLI behavior, query syntax, output formats, or the Python
API.

## Releases
Maintainers publish from GitHub Releases:

1. Update `pyproject.toml`, `jonq/constants.py`, and `CHANGELOG.md`
2. Open and merge the release prep PR
3. Create a GitHub Release for the version tag
4. The release workflow builds the package and publishes it to PyPI

PyPI publishing uses trusted publishing, so the PyPI project must allow this
repository and the `pypi` GitHub environment.

## Need Help?
Open an issue with your question!

Thanks for contributing!
