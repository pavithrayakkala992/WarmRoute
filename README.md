# WarmRoute — Winter relief coordination

WarmRoute connects donation collection points, shelters and volunteers so winter essentials can be matched and delivered with less coordination overhead.

## What works in this MVP

- Donation inventory registration (blankets, jackets, woollen caps, gloves and socks).
- Shelter requests with Critical / High / Medium / Low urgency.
- Explainable matching: urgency-first; exact same-area matches get a proximity preference. Other locations are explicitly flagged for volunteer confirmation; the app does not invent road distances.
- Volunteer pickup workflow: Open → Claimed → Picked up → Delivered.
- Atomic SQLite transactions and conditional stock checks prevent two volunteers from claiming the same task or claiming more stock than is available.
- Impact dashboard, persistent local SQLite database, seeded demo data.

## Run locally (Windows PowerShell)

```powershell
cd D:\WarmRoute
python app.py
```

Open http://127.0.0.1:8000. Stop the server with Ctrl+C. The SQLite database is created at `data/warmroute.db`.

The app uses only Python's standard library. No pip packages or Docker are required for the local demo.

## AWS architecture

`template.yaml` defines an AWS SAM application with an HTTP API, Python 3.13 Lambda function, and DynamoDB on-demand table. `aws_lambda/handler.py` contains a DynamoDB-backed API adapter; its claim operation uses DynamoDB `TransactWriteItems` with conditions on task state and available inventory.

The local demo is a working SQLite-backed implementation of the same workflow. The included SAM template is infrastructure source, not proof of a deployed AWS service. Deploy to AWS only after confirming an eligible no-cost account/credits and setting a budget; do not deploy if billing terms are unclear.

Validate the template with:

```powershell
sam validate --template-file template.yaml
sam build --template-file template.yaml
```

`sam local` commands require Docker. This project does not require Docker to run its local demo.

## Suggested demo flow

1. Show the dashboard and seeded winter-relief needs.
2. Add a donation and a shelter request.
3. Generate matches and explain the urgency/location score.
4. Claim a pickup with a volunteer name.
5. Mark it Picked up, then Delivered.
6. Show inventory and shelter need update, plus delivered impact count.
7. Explain the AWS SAM architecture and DynamoDB transaction that protects stock from duplicate claims.

## Data and safety notes

- Seeded rows are illustrative demo data, not real shelter or donor records.
- Location matching is intentionally conservative. It only treats identical location strings as same-area; this is not a road-distance calculation.
- No personal data is required beyond a demo volunteer name.

## AI/tool disclosure

For the submission, accurately disclose any AI coding or writing assistance used, what it helped with, and what you personally reviewed, tested and changed. Do not claim services were deployed unless you actually deploy and verify them.

## Verification status

The following checks have been completed:

- Local application workflow manually tested, including matching, volunteer pickup, and delivery.
- Automated test: `python -m unittest test_app.py -v` — 1 test passed.
- SAM template validation passed using `sam validate --lint`.
- SAM build completed successfully with boto3 packaged.
- Built Lambda health endpoint tested locally and returned HTTP 200.

The DynamoDB integration has not been tested against a live AWS table. The application has not been deployed to AWS.

## AI assistance disclosure

AI assistance was used for project planning, architecture guidance, code drafting, debugging, and documentation. I ran the local application, performed the available tests, reviewed the project files, and verified the SAM build. The AWS deployment and live DynamoDB integration remain unverified.
