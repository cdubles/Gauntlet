# Gauntlet

A multi-agent coding pipeline where every change has to clear tests and a security gate before it can merge, benchmarked against a single agent.

Work in progress.

## Development setup

```sh
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env             # then add your ANTHROPIC_API_KEY
pytest
```
