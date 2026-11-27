# zeeland-tides

Tidal model of the Zeeland delta in D-Flow FM, run through eWaterCycle, with a CF master dataset.
The full specification is in [docs/spec.md](docs/spec.md); decisions are logged in
[reports/decision_log.md](reports/decision_log.md).

## Setup

```shell
git clone <repo-url> zeeland-tides && cd zeeland-tides
./scripts/bootstrap.sh
source .venv/bin/activate
pytest
```

Credentials (CDS, AVISO) go in environment variables only, never in this repository.
