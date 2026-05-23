# Commercial Loan Document Analyzer

A small FastAPI + vanilla JS web app that ingests commercial financial
statements (P&L, balance sheet, cash flow, tax returns) as PDFs, sends them
to the Anthropic Claude API for structured extraction, and computes
underwriting metrics.

## Metrics produced

- **Gross Revenue** — top-line revenue from the income statement
- **Gross Expenses** — total expenses (falls back to operating expenses)
- **NOI** (Net Operating Income) — uses stated NOI if present, otherwise
  `Revenue − Operating Expenses`
- **Annual Debt Service** — from cash flow data or `Principal + Interest`
- **DSCR** — `NOI / Annual Debt Service`
- **Loan Amount** — from the document, or supplied by the user
- **Property Value** — from the document, or supplied by the user
- **LTV** — `Loan Amount / Property Value`

When the source document is missing a figure (e.g. there's no appraisal in a
P&L), the UI shows an "Optional overrides" section so the analyst can supply
the loan amount, property value, and/or annual debt service manually.

## Project layout

```
loan-doc-analyzer/
├── main.py              # FastAPI backend (Claude PDF analysis + metric math)
├── requirements.txt
├── Procfile             # Railway / Heroku-style start command
├── railway.json         # Railway build & deploy config
├── runtime.txt          # Pin Python 3.11
├── .env.example
├── .gitignore
├── README.md
└── static/
    ├── index.html
    ├── styles.css
    └── app.js
```

The Claude API key is read from the `ANTHROPIC_API_KEY` environment variable
on the server. It is never sent to the browser and never appears in the
frontend bundle.

## Run locally

```bash
git clone <your-repo-url>
cd loan-doc-analyzer

python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and set ANTHROPIC_API_KEY=sk-ant-...

export $(grep -v '^#' .env | xargs)  # or use a tool like direnv / dotenv
uvicorn main:app --reload --port 8000
```

Open <http://localhost:8000>, upload a PDF, and you should get back a summary
table within ~30 seconds.

You can also hit the health endpoint to confirm the key is wired up:

```bash
curl http://localhost:8000/healthz
```

## Deploy to Railway

1. Push this directory to a GitHub repo.
2. In Railway, click **New Project → Deploy from GitHub repo** and pick the
   repo.
3. Railway will auto-detect Python via Nixpacks and use `railway.json` /
   `Procfile` to start the app.
4. Open the project's **Variables** tab and add:
   - `ANTHROPIC_API_KEY` = your key from <https://console.anthropic.com>
   - *(optional)* `ANTHROPIC_MODEL` = `claude-opus-4-5` (default) or
     another current model ID
   - *(optional)* `MAX_UPLOAD_BYTES` = `26214400` (default 25 MB)
5. Railway will redeploy automatically and assign a public URL under
   **Settings → Networking → Generate Domain**.

That's it — the app will be live at the generated URL. Pushes to the linked
branch trigger redeploys.

### Using the Railway CLI instead

```bash
npm i -g @railway/cli
railway login
railway init
railway up
railway variables set ANTHROPIC_API_KEY=sk-ant-...
railway domain
```

## How the analysis works

1. The PDF is uploaded to `POST /analyze` as multipart form data (limit 25 MB
   by default; configurable via `MAX_UPLOAD_BYTES`).
2. The backend base64-encodes the PDF and sends it to Claude as a
   `document` content block alongside an extraction prompt that defines a
   strict JSON schema.
3. Claude returns a JSON object with raw figures from the statement.
4. `compute_metrics()` derives DSCR, NOI, LTV, gross revenue, and gross
   expenses, preferring stated values and falling back to computed ones.
5. The frontend renders a summary table plus the raw extracted JSON so the
   analyst can spot-check Claude's reading.

## Security notes

- The API key is loaded only from `ANTHROPIC_API_KEY` on the server. The
  frontend never sees it.
- Uploads are constrained by size (`MAX_UPLOAD_BYTES`) and extension (`.pdf`).
- Files are processed in-memory and not persisted to disk.
- Consider adding authentication (e.g. Railway's built-in basic auth, or a
  reverse proxy) before exposing this publicly — there is no auth layer in
  this template.

## Notes & limitations

- Numbers are only as good as Claude's reading of the PDF. Always
  spot-check against the source document, especially for scanned or
  low-quality PDFs.
- Tax returns vary widely in format. For oddly-structured filings you may
  need to provide loan amount / property value / debt service manually via
  the overrides panel.
- The model name in `main.py` defaults to a current Claude model; override
  via the `ANTHROPIC_MODEL` env var if you want to pin a specific version.
