"""
Commercial Loan Document Analyzer
FastAPI backend that uses the Anthropic Claude API to extract and compute
underwriting metrics from financial statement PDFs.
"""

import base64
import json
import os
import re
from pathlib import Path
from typing import Any

from anthropic import Anthropic
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

API_KEY = os.environ.get("ANTHROPIC_API_KEY")
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-5")
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", 25 * 1024 * 1024))  # 25 MB

if not API_KEY:
    # Don't crash on import - let the endpoint return a clear error.
    print("WARNING: ANTHROPIC_API_KEY is not set. Set it before calling /analyze.")

client = Anthropic(api_key=API_KEY) if API_KEY else None

app = FastAPI(title="Commercial Loan Document Analyzer")

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


EXTRACTION_PROMPT = """You are a senior commercial credit analyst. The attached
PDF contains one or more financial statements (P&L / income statement, balance
sheet, cash flow statement, or tax returns) for a commercial loan applicant.

Read every page carefully and return a SINGLE JSON object — no prose, no
markdown fences, just JSON — with this exact shape:

{
  "document_type": "string (e.g. 'P&L', 'Balance Sheet', 'Tax Return - Form 1120', 'Cash Flow Statement', or 'Mixed')",
  "borrower_name": "string or null",
  "period": "string describing the reporting period (e.g. 'FY2024', 'YTD 2025-09-30') or null",
  "currency": "ISO code if shown, else 'USD'",

  "income_statement": {
    "gross_revenue": number | null,
    "total_expenses": number | null,
    "operating_expenses": number | null,
    "cost_of_goods_sold": number | null,
    "net_operating_income": number | null,
    "ebitda": number | null,
    "depreciation": number | null,
    "amortization": number | null,
    "interest_expense": number | null,
    "net_income": number | null
  },

  "balance_sheet": {
    "total_assets": number | null,
    "total_liabilities": number | null,
    "total_equity": number | null,
    "current_assets": number | null,
    "current_liabilities": number | null,
    "cash": number | null,
    "property_value": number | null,
    "outstanding_loan_balance": number | null
  },

  "cash_flow": {
    "operating_cash_flow": number | null,
    "annual_debt_service": number | null,
    "principal_payments": number | null,
    "interest_payments": number | null
  },

  "property": {
    "appraised_value": number | null,
    "loan_amount_requested": number | null
  },

  "notes": "string — anything material the underwriter should know (one-time items, add-backs, data quality issues, missing pages, etc.)"
}

Rules:
- Use raw dollar amounts (e.g. 1250000, not "$1.25M"). No thousands separators, no currency symbols.
- If a value is shown in thousands or millions on the statement, convert it to actual dollars.
- Use null for any field that is genuinely not present. Do not guess.
- If the document covers multiple periods, use the most recent full period and mention older periods in `notes`.
- NOI = revenue - operating expenses (exclude interest, taxes, depreciation, amortization). If NOI is stated explicitly, prefer the stated number.
- Output JSON only. No backticks, no commentary.
"""


def _strip_json(text: str) -> str:
    """Pull a JSON object out of Claude's response, tolerating ```json fences."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    # Fallback: grab the outermost {...} if there's any extra prose.
    if not text.startswith("{"):
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            text = match.group(0)
    return text


def _num(x: Any) -> float | None:
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(str(x).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None


def compute_metrics(extracted: dict, loan_amount_override: float | None,
                    property_value_override: float | None,
                    annual_debt_service_override: float | None) -> dict:
    """Derive DSCR, NOI, LTV, gross revenue, and gross expenses from extracted data."""
    inc = extracted.get("income_statement") or {}
    bs = extracted.get("balance_sheet") or {}
    cf = extracted.get("cash_flow") or {}
    prop = extracted.get("property") or {}

    gross_revenue = _num(inc.get("gross_revenue"))
    op_expenses = _num(inc.get("operating_expenses"))
    total_expenses = _num(inc.get("total_expenses"))
    stated_noi = _num(inc.get("net_operating_income"))

    if stated_noi is not None:
        noi = stated_noi
        noi_source = "extracted from document"
    elif gross_revenue is not None and op_expenses is not None:
        noi = gross_revenue - op_expenses
        noi_source = "computed: revenue - operating expenses"
    else:
        noi = None
        noi_source = "insufficient data"

    ads = (annual_debt_service_override
           if annual_debt_service_override is not None
           else _num(cf.get("annual_debt_service")))
    if ads is None:
        interest = _num(cf.get("interest_payments")) or _num(inc.get("interest_expense"))
        principal = _num(cf.get("principal_payments"))
        if interest is not None and principal is not None:
            ads = interest + principal

    if noi is not None and ads and ads > 0:
        dscr = round(noi / ads, 3)
        dscr_source = f"NOI ({noi:,.0f}) / Annual Debt Service ({ads:,.0f})"
    else:
        dscr = None
        dscr_source = "insufficient data (need NOI and annual debt service)"

    loan_amount = (loan_amount_override
                   if loan_amount_override is not None
                   else _num(prop.get("loan_amount_requested"))
                   or _num(bs.get("outstanding_loan_balance")))
    property_value = (property_value_override
                      if property_value_override is not None
                      else _num(prop.get("appraised_value"))
                      or _num(bs.get("property_value")))

    if loan_amount and property_value and property_value > 0:
        ltv = round(loan_amount / property_value, 4)
        ltv_source = f"Loan ({loan_amount:,.0f}) / Value ({property_value:,.0f})"
    else:
        ltv = None
        ltv_source = "insufficient data (need loan amount and property value)"

    gross_expenses = total_expenses if total_expenses is not None else op_expenses

    return {
        "gross_revenue": gross_revenue,
        "gross_expenses": gross_expenses,
        "noi": noi,
        "noi_source": noi_source,
        "annual_debt_service": ads,
        "dscr": dscr,
        "dscr_source": dscr_source,
        "loan_amount": loan_amount,
        "property_value": property_value,
        "ltv": ltv,
        "ltv_source": ltv_source,
    }


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/healthz")
def health():
    return {"ok": True, "model": MODEL, "api_key_configured": bool(API_KEY)}


@app.post("/analyze")
async def analyze(
    file: UploadFile = File(...),
    loan_amount: str | None = Form(None),
    property_value: str | None = Form(None),
    annual_debt_service: str | None = Form(None),
):
    if client is None:
        raise HTTPException(
            status_code=500,
            detail="Server is missing ANTHROPIC_API_KEY environment variable.",
        )

    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF uploads are supported.")

    pdf_bytes = await file.read()
    if len(pdf_bytes) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(pdf_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large. Limit is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
        )

    pdf_b64 = base64.standard_b64encode(pdf_bytes).decode("utf-8")

    try:
        message = client.messages.create(
            model=MODEL,
            max_tokens=4096,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "document",
                            "source": {
                                "type": "base64",
                                "media_type": "application/pdf",
                                "data": pdf_b64,
                            },
                        },
                        {"type": "text", "text": EXTRACTION_PROMPT},
                    ],
                }
            ],
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Claude API error: {e}")

    raw_text = "".join(
        block.text for block in message.content if getattr(block, "type", "") == "text"
    )

    try:
        extracted = json.loads(_strip_json(raw_text))
    except json.JSONDecodeError:
        return JSONResponse(
            status_code=502,
            content={
                "error": "Claude returned non-JSON output.",
                "raw_response": raw_text,
            },
        )

    metrics = compute_metrics(
        extracted,
        loan_amount_override=_num(loan_amount),
        property_value_override=_num(property_value),
        annual_debt_service_override=_num(annual_debt_service),
    )

    return {
        "filename": file.filename,
        "model": MODEL,
        "extracted": extracted,
        "metrics": metrics,
    }
