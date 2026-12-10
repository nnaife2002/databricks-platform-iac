# Databricks Platform as Code, with Observability

Terraform-managed Databricks platform — Unity Catalog, governed clusters,
a scheduled observability job — plus data contracts enforced in CI and a
Python observability module that checks freshness, volume and schema drift
over Delta Lake tables.

> **A note on what this is:** a personal portfolio project by Ike Emodi,
> Senior Data Engineer. It is not affiliated with any employer, and the
> sample data is synthetic. It exists to show how I would run a governed
> data platform: infrastructure as code, contracts as the source of truth,
> and checks that fail loudly instead of silently publishing bad data.

## Why this project

Most data-platform failures are not Spark failures. They are a feed that
stopped arriving, a table that halved in size overnight, or a column that
changed type and broke every downstream model. This project addresses all
three, in the places where they should be caught:

- **Before merge** — data contracts in `contracts/` are enforced by CI.
  A breaking schema change fails the build.
- **Every morning** — a scheduled Databricks job runs freshness, volume
  and schema-drift checks and writes the results to a Delta table.
- **At the platform layer** — Terraform provisions the catalog, schemas,
  cluster policy and job, so the platform is reproducible and reviewable.

## Architecture

```mermaid
flowchart TB
    subgraph TF["Terraform — Databricks provider"]
        CAT["Unity Catalog\nplatform catalog"]
        SCH["Schemas\nbronze · silver · gold · observability"]
        POL["Cluster policy\ngoverned job clusters"]
        JOB["Scheduled job\n06:00 Europe/London"]
        SP["Service principal\nread-only grants"]
        NB["Notebook\nobservability_job.py"]
        CAT --> SCH
        POL --> JOB
        NB --> JOB
        SP --> SCH
    end

    subgraph Contracts["Data contracts — CI gate"]
        YAML["contracts/*.yaml\nschema · freshness SLA · volume band"]
        CHK["scripts/check_contracts.py\nbreaking change → build fails"]
        YAML --> CHK
    end

    subgraph Obs["Observability — Python module"]
        DELTA[("Delta tables")]
        MOD["observability/checks.py\nfreshness · volume · schema drift"]
        ALERT["Alerts\nstdout / JSON / webhook"]
        DELTA --> MOD --> ALERT
    end

    JOB --> DELTA
    CHK --> DELTA
```

## Stack

| Layer | Technology | Version |
| --- | --- | --- |
| Infrastructure as code | Terraform | `>= 1.9.0, < 2.0.0` |
| Databricks provider | `databricks/databricks` | `~> 1.147.0` |
| Lakehouse | Unity Catalog, Delta Lake, Spark 16.4 LTS | — |
| Observability | Python, delta-rs (`deltalake`), PyArrow | 3.12 / 1.0.0 / 18.1.0 |
| Contracts | YAML, enforced by `scripts/check_contracts.py` | — |
| CI | GitHub Actions | — |

## Repository layout

```
.
├── terraform/                  # Databricks platform (catalog, schemas,
│   ├── main.tf                 #   grants, cluster policy, job, SP)
│   ├── variables.tf
│   ├── outputs.tf
│   ├── versions.tf             # pinned Terraform + provider versions
│   ├── terraform.tfvars.example
│   └── files/
│       └── observability_job.py  # scheduled notebook (Spark version of the checks)
├── observability/              # Python checks (local / CI version)
│   ├── checks.py               # freshness, volume, schema drift
│   └── alerts.py               # text + JSON reports, webhook delivery
├── contracts/                  # data contracts (schema, SLA, volume band)
│   ├── customers.yaml
│   └── orders.yaml
├── scripts/
│   ├── make_sample_delta.py    # generates sample Delta tables
│   ├── run_checks.py           # run observability checks for one table
│   └── check_contracts.py      # enforce a contract in CI
├── tests/                      # pytest: checks + contract enforcement
└── .github/workflows/ci.yml    # fmt/validate, pytest, checks, contracts
```

## Quickstart — run the checks from a clean clone

```bash
git clone <your-fork-url>
cd databricks-platform-iac

python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Build the sample Delta tables (synthetic data, regenerated each time)
python scripts/make_sample_delta.py

# Run the observability checks against the contracts
python scripts/run_checks.py --table examples/sample_delta/customers --contract contracts/customers.yaml
python scripts/run_checks.py --table examples/sample_delta/orders --contract contracts/orders.yaml

# Enforce the contracts (what CI runs on every pull request)
python scripts/check_contracts.py --table examples/sample_delta/customers --contract contracts/customers.yaml

# Run the test suite
python -m pytest -q
```

Expected output: all checks `PASS`, both contracts satisfied, 16 tests passing.

### What the checks do

- **Freshness** — fails if the newest row in the timestamp column is older
  than the SLA in the contract (24h for the samples). An empty table fails.
- **Volume** — fails if the row count falls outside the band in the
  contract. A sudden drop usually means a feed failed; a jump usually
  means a duplicate load.
- **Schema drift** — fails if a contracted column is removed or changes
  type; warns (does not fail) if a column is added, so producers can
  evolve a table without breaking every consumer.

### Trying a breaking change

```bash
# Add a column to the sample table, then re-run the contract check:
# it warns but passes. Remove a column instead, and the build fails.
python - <<'EOF'
import pyarrow as pa
from deltalake import write_deltalake
write_deltalake("examples/sample_delta/customers",
                pa.table({"customer_id": [1], "email": ["a@example.com"],
                          "updated_at": [__import__("datetime").datetime.now(__import__("datetime").timezone.utc)]}),
                mode="overwrite", schema_mode="overwrite")
EOF
python scripts/check_contracts.py --table examples/sample_delta/customers --contract contracts/customers.yaml
# -> FAIL: missing column 'country_code' ...
```

## Pointing it at a real workspace

CI **validates but never applies** the Terraform. To apply it yourself:

```bash
cd terraform
terraform init
terraform plan -var="workspace_host=https://adb-<id>.<region>.azuredatabricks.net"
terraform apply
```

Authentication uses environment variables — never credentials in the repo:

```bash
export DATABRICKS_HOST="https://adb-<id>.<region>.azuredatabricks.net"
export DATABRICKS_TOKEN="<personal access token>"
# or use a service principal:
export DATABRICKS_CLIENT_ID="<application id>"
export DATABRICKS_CLIENT_SECRET="<secret>"
```

What gets created: a `platform` catalog with `bronze`, `silver`, `gold`
and `observability` schemas; a read-only service principal with
`USE_CATALOG` / `USE_SCHEMA` / `SELECT` (plus `MODIFY` on the
observability schema only, so the job can write its own results); a
cluster policy pinning job clusters to a fixed runtime with 1–4 workers;
and a daily 06:00 job that runs the observability notebook and writes
one row per check into `platform.observability.check_results`. The job
is created **paused** — run it once manually, check the results, then
unpause it. The service principal's secret must be created outside
Terraform (workspace UI or Azure Key Vault) and is never stored here.

No backend is configured in `versions.tf` on purpose: add your own
(e.g. `azurerm`) before applying in a team setting.

## Design decisions

- **Contracts are the source of truth.** The same YAML drives the CI
  gate and the runtime checks, so the thing CI enforces is the thing
  production monitors. One definition, two enforcement points.
- **Checks run without Spark locally.** The Python module uses delta-rs,
  so the checks run in CI and on a laptop with no JVM. The Databricks
  notebook (`terraform/files/observability_job.py`) is the Spark
  implementation of the same three checks for the scheduled job.
- **Read-only by default.** The observability service principal can read
  the lakehouse and write only its own results table. Least privilege is
  a design choice, not an afterthought.
- **Breaking vs additive.** Removing a column or changing a type fails
  the build. Adding a nullable column warns. This is the distinction
  that lets producers evolve tables without a change freeze.
- **Fail loudly.** A failed check exits non-zero and, in the Databricks
  job, raises after writing the results — so the failure is both recorded
  and visible, never silently swallowed.

## Limitations

- The sample data is synthetic and tiny; the checks are written for
  small-to-medium tables (they read the full table for the volume and
  null checks). On very large tables, use the Databricks notebook
  version, which pushes the aggregation to Spark.
- Alerting is stdout/JSON plus an optional webhook
  (`OBSERVABILITY_WEBHOOK_URL`); there is no PagerDuty/Opsgenie
  integration yet.
- The Terraform has no remote backend configured (see above).

## License

MIT — see [LICENSE](LICENSE).
