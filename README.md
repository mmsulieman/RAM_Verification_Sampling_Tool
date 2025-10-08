# TargetVerify Sampler v7 – PPS → 30/30 per Kebele → Systematic HH

A Streamlit app for **targeting verification**:
1) **PPS village selection** from a single roster,
2) **30 Eligible + 30 Non‑eligible per kebele** (total 60), proportionally split across the kebele’s **PPS‑sampled villages** by each group’s capacity,
3) **Systematic household selection** within each village × group with reproducible seeds,
4) **PDF outputs** (consolidated and per unit) with **WFP blue header** and optional logo.

---

## 📦 Package Contents
- `app.py` – the app (single file)
- `requirements.txt` – dependencies
- `README.md` – this guide
- `sample_roster.xlsx` and `sample_roster.csv` – sample data for quick testing

## 🔧 Requirements
- Python **3.9+** (recommended 3.10/3.11)
- Install deps: `pip install -r requirements.txt`

## ▶️ Run Locally
```bash
streamlit run app.py
```
Open the URL Streamlit prints (usually `http://localhost:8501`).

## 🚀 Deploy on Streamlit Cloud
- Create a repo (or upload this ZIP) with all files.
- Set the app entry point to `app.py`.
- If you change files, **Clear cache** and **Restart** to ensure updates load.

---

## 📥 Input Roster – Schema
**Required columns** (case-insensitive; common names are auto-mapped):
- `Woreda`, `Kebele`, `Village` (aka EA), `Eligibility`, `Household Head Name`

**Optional**: `HH_ID`, `Phone`, `Other ID`.

> Use the **Eligibility mapping** panel to define which raw labels count as **Eligible**. **All others are treated as Non‑eligible.** Common Non‑eligible labels: `NE`, `Non beneficiary`, `Ineligible`, `Not Eligible`, `Removed`, `Control`, `Phase-out`.

---

## 🧭 Workflow
### 1) Upload & Map Eligibility
- Upload your roster (Excel/CSV).
- In **Eligibility mapping**, select which labels are **Eligible**; others become **Non‑eligible**.
- Verify counts in the small summary table.

### 2) PPS Village Selection
- **PPS base**: `All households` (default) or based on `Eligible-only` / `Non-eligible-only`.
- **m** per kebele: fixed for all kebeles or rule-based (`default m`, `threshold`, `m when ≥ threshold`).
- **Seed** (optional) → deterministic draws.
- Click **Run PPS Village Sampling**. Review sampled villages & kebele summary. Download CSV/XLSX.

### 3) 30/30 per Kebele → Proportionate Split → Systematic HH
- By default each kebele gets **30 Eligible + 30 Non‑eligible** (toggle **Advanced** to override totals).
- The app splits those totals **proportionally** across **only the PPS‑sampled villages** using each village’s capacity **by group** (capped at availability; remainders by largest fractional remainder).
- Inside each village × group: sort by your `Order by` column (default `hh_id`, fallback `head_name → hh_id`) and **systematically sample** using a random start and interval.
- Download **HH_Sample** CSV/XLSX and view the **per‑village quotas**.

### 4) PDF Outputs
- **🖨️ Consolidated PDF**: sections for each *Woreda / Kebele / Village*.
- **📦 Per‑unit PDFs (ZIP)**: one PDF per *Woreda–Kebele–Village*.
- Headers styled with **WFP blue** (`#00AEEF`) and optional logo (`assets/wfp_logo.png`).

---

## 🔁 Reproducibility
- PPS RNG seed combines `(seed, woreda, kebele)`; HH RNG seed combines `(seed, woreda, kebele, village, group)`.
- Same seed + same data → same sample.

## ⚠️ Edge Cases
- If **capacity < target** for a kebele/group, selection is capped at available HHs.
- If PPS sampled villages lack Non‑eligible HHs, the **Non‑eligible share can be 0** for that kebele unless you adjust PPS base or resample.
- If `Order by` column is missing, stable fallback `head_name → hh_id` is used.

## 🆘 Troubleshooting
- **Only Eligible HHs in output** → Check **Eligibility mapping** and ensure your Non‑eligible labels are not included in the Eligible list.
- **No PDFs** → Ensure `reportlab` is installed (it is in `requirements.txt`) and try again; check logs for any errors.
- **Sidebar hidden** → The sidebar is set to **expanded** by default. On small screens, use the **Help & Guide** expander under the title.

## 🧪 Sample Files
Use the **Sample files** expander in the app to download `sample_roster.xlsx`/`.csv` for quick testing. They include two woredas (`Jijiga`, `Awbare`), with multiple kebeles/villages and both eligibility groups, plus one kebele intentionally under capacity to show capping.

## 🏷️ Branding
- Footer: **WFP Ethiopia – Somali Region (Jijiga Area Office)**.
- PDF header: WFP blue band; optional logo auto-detected from `assets/wfp_logo.png` if present.

## 🗒️ Changelog
- **v7**: Collapsible **Help & Guide** in sidebar, inline **Sample files** downloads, fixed PDF imports, WFP blue headers, stronger README, and robust 30/30 HH stage.
