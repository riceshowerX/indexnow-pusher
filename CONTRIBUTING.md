# Contributing to indexnow-pusher

Thanks for considering contributing! This project aims to stay small, zero-dependency, and safe to run locally.

## Development setup

- Python **3.8+** (standard library only — no `pip install` required).
- Clone the repository and run from the project root.

## Running tests

```bash
python -m unittest discover -s tests -v
```

Tests spin up local mock HTTP servers on `127.0.0.1` and **never** send traffic to real websites or search engines. Please keep it that way — do not make tests depend on external network access.

## Guidelines

1. **Zero third-party dependencies**: keep runtime code pure Python stdlib so users can run it anywhere with a clean Python install.
2. **Protect user privacy**: never log, upload, or commit real domains, keys, URL lists, or `state.json` / `config.json` / `key_files/`.
3. **Loopback only**: the local Web UI must always bind to `127.0.0.1` (never `0.0.0.0`).
4. **Respect search engines**: always throttle requests, back off on `429`, and default to incremental (not full-site) submissions.
5. Keep changes focused and add unit tests for new behavior. Open an issue or PR describing the problem and the proposed solution.

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
