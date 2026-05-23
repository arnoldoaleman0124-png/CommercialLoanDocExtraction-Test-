const form = document.getElementById("upload-form");
const submitBtn = document.getElementById("submit");
const statusEl = document.getElementById("status");
const resultsEl = document.getElementById("results");
const summaryBody = document.querySelector("#summary-table tbody");
const docDetails = document.getElementById("doc-details");
const docNotes = document.getElementById("doc-notes");
const rawJson = document.getElementById("raw-json");

function setStatus(message, kind = "loading") {
  statusEl.textContent = message;
  statusEl.className = `status ${kind}`;
}

function clearStatus() {
  statusEl.className = "status hidden";
  statusEl.textContent = "";
}

function fmtCurrency(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return null;
  return n.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  });
}

function fmtRatio(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return null;
  return n.toFixed(2) + "x";
}

function fmtPct(n) {
  if (n === null || n === undefined || Number.isNaN(n)) return null;
  return (n * 100).toFixed(1) + "%";
}

function renderRow(label, value, source) {
  const tr = document.createElement("tr");
  const tdLabel = document.createElement("td");
  tdLabel.textContent = label;

  const tdValue = document.createElement("td");
  const valueSpan = document.createElement("span");
  if (value === null || value === undefined) {
    valueSpan.textContent = "—";
    valueSpan.className = "missing";
  } else {
    valueSpan.textContent = value;
    valueSpan.className = "value";
  }
  tdValue.appendChild(valueSpan);

  const tdSrc = document.createElement("td");
  if (source) {
    const s = document.createElement("span");
    s.textContent = source;
    s.className = "src";
    tdSrc.appendChild(s);
  }

  tr.appendChild(tdLabel);
  tr.appendChild(tdValue);
  tr.appendChild(tdSrc);
  return tr;
}

function renderResults(data) {
  const { extracted, metrics } = data;
  summaryBody.innerHTML = "";
  docDetails.innerHTML = "";

  summaryBody.appendChild(renderRow("Gross Revenue", fmtCurrency(metrics.gross_revenue)));
  summaryBody.appendChild(renderRow("Gross Expenses", fmtCurrency(metrics.gross_expenses)));
  summaryBody.appendChild(renderRow("Net Operating Income (NOI)", fmtCurrency(metrics.noi), metrics.noi_source));
  summaryBody.appendChild(renderRow("Annual Debt Service", fmtCurrency(metrics.annual_debt_service)));
  summaryBody.appendChild(renderRow("DSCR", fmtRatio(metrics.dscr), metrics.dscr_source));
  summaryBody.appendChild(renderRow("Loan Amount", fmtCurrency(metrics.loan_amount)));
  summaryBody.appendChild(renderRow("Property Value", fmtCurrency(metrics.property_value)));
  summaryBody.appendChild(renderRow("LTV", fmtPct(metrics.ltv), metrics.ltv_source));

  const details = [
    ["File", data.filename],
    ["Model", data.model],
    ["Document Type", extracted.document_type],
    ["Borrower", extracted.borrower_name],
    ["Period", extracted.period],
    ["Currency", extracted.currency],
  ];
  for (const [k, v] of details) {
    if (v === null || v === undefined || v === "") continue;
    const dt = document.createElement("dt");
    dt.textContent = k;
    const dd = document.createElement("dd");
    dd.textContent = v;
    docDetails.appendChild(dt);
    docDetails.appendChild(dd);
  }

  docNotes.textContent = extracted.notes || "(none)";
  rawJson.textContent = JSON.stringify(extracted, null, 2);
  resultsEl.classList.remove("hidden");
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const fileInput = document.getElementById("file");
  if (!fileInput.files.length) return;

  const fd = new FormData();
  fd.append("file", fileInput.files[0]);
  for (const id of ["loan_amount", "property_value", "annual_debt_service"]) {
    const v = document.getElementById(id).value;
    if (v !== "") fd.append(id, v);
  }

  submitBtn.disabled = true;
  resultsEl.classList.add("hidden");
  setStatus("Uploading and analyzing — this can take 20–60 seconds for a multi-page PDF…", "loading");

  try {
    const resp = await fetch("/analyze", { method: "POST", body: fd });
    const json = await resp.json();
    if (!resp.ok) {
      const msg = json.detail || json.error || `HTTP ${resp.status}`;
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    clearStatus();
    renderResults(json);
  } catch (err) {
    setStatus(`Error: ${err.message}`, "error");
  } finally {
    submitBtn.disabled = false;
  }
});
