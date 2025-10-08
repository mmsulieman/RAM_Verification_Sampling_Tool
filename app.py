# app.py
# TargetVerify Sampler v7
# PPS → 30/30 per Kebele → Systematic HH
# - Sidebar Help & Guide EXPANDER (collapsible)
# - Hint under title + WFP Ethiopia Somali Region footer
# - Eligibility mapping panel
# - PPS village selection
# - 30/30 per kebele split proportionately across PPS-sampled villages
# - Systematic HH selection per village × group
# - PDF exports (Consolidated + Per Woreda/Kebele/Village ZIP) with WFP blue header

from pathlib import Path
import io
import math
import hashlib
import zipfile
import numpy as np
import pandas as pd
import streamlit as st

# PDF
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
try:
    from reportlab.lib.utils import ImageReader
except Exception:
    ImageReader = None

ASSETS_LOGO = Path("assets/wfp_logo.png")
ASSETS_FAVICON = Path("assets/favicon.png")
PAGE_ICON = str(ASSETS_FAVICON) if ASSETS_FAVICON.exists() else (str(ASSETS_LOGO) if ASSETS_LOGO.exists() else None)
st.set_page_config(page_title="TargetVerify Sampler – PPS → 30/30 → Systematic HH", page_icon=PAGE_ICON, layout="wide", initial_sidebar_state="expanded")

# --------------------- Footer ---------------------
FOOTER_HTML = """
<style>
.footer {position: fixed; left: 0; bottom: 0; width: 100%; background: #f6f8fa; color: #222; text-align: center; padding: 6px 6px; border-top: 1px solid #e5e7eb; font-size: 12px;}
.footer a {text-decoration: none; color: #0366d6;}
</style>
<div class='footer'>
  <b>WFP Ethiopia – Somali Region (Jijiga Area Office)</b> • Targeting Verification Sampler • © {year}
</div>
""".format(year=__import__('datetime').datetime.now().year)

# --------------------- Helpers ---------------------
def norm_cols(cols):
    return [str(c).strip().lower().replace("\n"," ").replace("\t"," ") for c in cols]

def read_single_file(file) -> pd.DataFrame:
    name = getattr(file, "name", "uploaded").lower()
    ext = name.split(".")[-1]
    try:
        if ext in ["xlsx","xls"]:
            df = pd.read_excel(file, engine=None)
        else:
            try:
                df = pd.read_csv(file)
            except UnicodeDecodeError:
                df = pd.read_csv(file, encoding="cp1252")
    except Exception as e:
        raise ValueError(f"Could not read input file: {e}")

    df.columns = norm_cols(df.columns)

    rename = {}
    for c in df.columns:
        if c in ["woreda"]: rename[c] = "woreda"
        if c in ["kebele"]: rename[c] = "kebele"
        if c in ["village","village / ea","ea","enumeration area"]: rename[c] = "village"
        if c in ["eligibility","eligible_flag","status","category","beneficiary_status"]: rename[c] = "eligibility"
        if c in ["household head name","hh head name","head name","hh_name","household_name"]: rename[c] = "head_name"
        if c in ["hh_id","hh id","household id","registration #","registration","id"]: rename[c] = "hh_id"
        if c in ["phone","phone (optional)","phone_number"]: rename[c] = "phone"
        if c in ["other id","other_id","alt id","alt_id"]: rename[c] = "other_id"
    df = df.rename(columns=rename)

    required = ["woreda","kebele","village","eligibility","head_name"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}. Expected at minimum: {required}")

    for c in ["woreda","kebele","village","eligibility","head_name"]:
        df[c] = df[c].astype(str).str.strip()

    for col in ["hh_id","phone","other_id"]:
        if col not in df.columns:
            df[col] = ""

    return df[["woreda","kebele","village","eligibility","head_name","hh_id","phone","other_id"]]

def rng_for_group(seed_base, *keys):
    if not seed_base:
        return np.random.default_rng()
    s = "::".join([str(seed_base)] + [str(k) for k in keys])
    h = int(hashlib.blake2b(s.encode("utf-8"), digest_size=8).hexdigest(), 16)
    return np.random.default_rng(h)

def _systematic_indices(N: int, n: int, rng: np.random.Generator):
    if N <= 0 or n <= 0:
        return [], None, None
    n_eff = min(int(n), int(N))
    interval = N / n_eff
    start = rng.uniform(0.0, interval)
    idxs = [int(np.floor(start + k*interval)) for k in range(n_eff)]
    seen, out = set(), []
    for i in idxs:
        j = min(max(i,0), N-1)
        if j not in seen:
            seen.add(j); out.append(j)
        if len(out) == n_eff:
            break
    return out, interval, start

# --------------------- Eligibility mapping ---------------------
def help_guide_md():
    return (
        """
**What this tool does**
1. **PPS village selection** using your roster-derived measures.
2. **Per-kebele 30/30 split** (Eligible & Non-eligible), proportionally allocated across the PPS-sampled villages by group capacity.
3. **Systematic HH selection** within each village × group.

**Common Non-eligible labels**
- `NE`, `Non-eligible`, `Non eligible`, `Not Eligible`, `Ineligible`, `Non beneficiary`, `Control`, `Phase-out`, `Removed`, `Inactive`.

**Troubleshooting**
- If you only get *Eligible* households: open **Eligibility mapping** and ensure your labels are mapped correctly.
- If a kebele shows <30 for a group: capacity is lower in its sampled villages; allocation is capped.

**Contact**
Jijiga AO – RAM/M&E Team
"""
    )

def build_label_sets(unique_values):
    elig_like = {"e","eligible","yes","y","1","true","beneficiary","targeted"}
    eligible = []
    for v in unique_values:
        t = v.strip().lower()
        if "elig" in t or t in elig_like:
            eligible.append(v)
    return sorted(set(eligible))

def normalize_eligibility(df: pd.DataFrame, eligible_labels):
    df = df.copy()
    df["eligibility_raw"] = df["eligibility"].astype(str)
    elig_norm = set([s.strip().lower() for s in eligible_labels])
    def map_label(x):
        t = str(x).strip().lower()
        return "Eligible" if t in elig_norm else "Non-eligible"
    df["eligibility"] = df["eligibility_raw"].map(map_label)
    return df

# --------------------- PPS ---------------------
def build_pps_frame(roster: pd.DataFrame, pps_base: str, dedup_names: bool):
    r = roster.copy()
    if dedup_names:
        r = (r.sort_values(["woreda","kebele","village","head_name"])\
               .drop_duplicates(["woreda","kebele","village","head_name"], keep="first"))
    if pps_base == "All households":
        grp = r.groupby(["woreda","kebele","village"], as_index=False).size().rename(columns={"size":"hhs"})
    elif pps_base == "Eligible-only":
        grp = r[r["eligibility"]=="Eligible"].groupby(["woreda","kebele","village"], as_index=False).size().rename(columns={"size":"hhs"})
    else:
        grp = r[r["eligibility"]=="Non-eligible"].groupby(["worera","kebele","village"], as_index=False).size().rename(columns={"size":"hhs"})
    # fix potential typo safeguard
    if 'worera' in grp.columns:
        grp = grp.rename(columns={'worera':'woreda'})
    grp["hhs"] = grp["hhs"].astype(float)
    grp = grp[grp["hhs"]>0].copy()
    return grp

def pps_select_systematic(cum_high, rng, m):
    n = len(cum_high)
    if n == 0: return []
    interval = 1.0 / max(m,1)
    start = rng.random() * interval
    idxs = []
    for k in range(m):
        u = start + k*interval
        if u >= 1.0:
            u -= math.floor(u)
        i = int(np.searchsorted(cum_high, u, side="left"))
        if i >= n: i = n-1
        idxs.append(i)
    seen, out = set(), []
    for i in idxs:
        if i not in seen:
            seen.add(i); out.append(i)
    return out

def sample_villages_pps(vdf: pd.DataFrame, method: str, m_default: int, threshold_n: int, m_large: int,
                        use_fixed_m: bool, fixed_m: int, seed_base: str):
    sampled_rows, diag_rows, kebele_summary = [], [], []
    for (w,k), g in vdf.groupby(["woreda","kebele"], sort=False):
        g = g.reset_index(drop=True)
        nvill = len(g)
        m = max(int(fixed_m if use_fixed_m else (m_large if nvill >= int(threshold_n) else m_default)), 1)
        g = g.copy()
        total = g["hhs"].sum()
        g["p"] = g["hhs"] / total if total>0 else 0
        g["cum_high"] = g["p"].cumsum(); g["cum_low"] = g["cum_high"] - g["p"]
        rng = rng_for_group(seed_base, w, k)
        if method == "Systematic":
            idxs = pps_select_systematic(g["cum_high"].to_numpy(), rng, m)
        else:
            draws = rng.random(m)
            idxs = []
            for u in draws:
                i = int(np.searchsorted(g["cum_high"].to_numpy(), u, side="left"))
                if i >= nvill: i = nvill-1
                if i not in idxs:
                    idxs.append(i)
            c=0
            while len(idxs) < min(m, nvill) and c < m*3:
                u = rng.random()
                i = int(np.searchsorted(g["cum_high"].to_numpy(), u, side="left"))
                if i >= nvill: i = nvill-1
                if i not in idxs: idxs.append(i)
                c+=1

        sel = g.iloc[idxs][["woreda","kebele","village","hhs"]]
        sampled_rows.append(sel)

        d = g.copy()
        d["method"] = method; d["m_requested"] = m; d["m_final"] = len(idxs); d["selected"] = False
        d.loc[d.index.isin(idxs), "selected"] = True
        diag_rows.append(d)

        kebele_summary.append({"Woreda":w, "Kebele":k, "#Villages":nvill, "Method":method, "m_used":int(m), "Total HHs":int(total)})

    sampled = pd.concat(sampled_rows, ignore_index=True) if sampled_rows else vdf.iloc[0:0]
    diagnostics = pd.concat(diag_rows, ignore_index=True) if diag_rows else vdf.iloc[0:0]
    summary = pd.DataFrame(kebele_summary)
    return sampled, diagnostics, summary

# --------------------- Allocation & HH selection ---------------------
def _proportionate_allocate_per_kebele(roster: pd.DataFrame, sv: pd.DataFrame,
                                       kebele_nE: int, kebele_nNE: int):
    sub = roster.copy()
    sub['eligibility'] = sub['eligibility'].astype(str)

    gcounts = (sub.groupby(['woreda','kebele','village','eligibility'], as_index=False)
                 .size().rename(columns={'size':'N'}))

    sv_keys = sv[['woreda','kebele','village']].drop_duplicates()
    gcounts = gcounts.merge(sv_keys, on=['woreda','kebele','village'], how='inner')

    out_quota_rows = []
    for (w,k), gk in gcounts.groupby(['woreda','kebele'], sort=False):
        for group, kebele_target in [('Eligible', int(kebele_nE)), ('Non-eligible', int(kebele_nNE))]:
            gkg = gk[gk['eligibility']==group].copy()
            villages_all = sv_keys[(sv_keys['woreda']==w)&(sv_keys['kebele']==k)]['village'].unique().tolist()
            if gkg.empty or kebele_target <= 0:
                for v in villages_all:
                    out_quota_rows.append({'woreda':w,'kebele':k,'village':v,'group':group,'n_target':0,'capacity':0})
                continue

            gkg = gkg.rename(columns={'N':'capacity'})
            total_cap = int(gkg['capacity'].sum())
            quota_eff = min(int(kebele_target), total_cap)
            if total_cap == 0 or quota_eff == 0:
                for v in villages_all:
                    cap = int(gkg[gkg['village']==v]['capacity'].iloc[0]) if v in set(gkg['village']) else 0
                    out_quota_rows.append({'woreda':w,'kebele':k,'village':v,'group':group,'n_target':0,'capacity':cap})
                continue

            gkg['raw'] = gkg['capacity'] * (quota_eff / total_cap)
            gkg['floor'] = np.floor(gkg['raw']).astype(int)
            gkg['rem'] = gkg['raw'] - gkg['floor']
            over = gkg['floor'] > gkg['capacity']
            if over.any():
                gkg.loc[over, 'floor'] = gkg.loc[over, 'capacity']

            assigned = int(gkg['floor'].sum())
            left = int(quota_eff - assigned)
            while left > 0:
                gkg['remaining_cap'] = gkg['capacity'] - gkg['floor']
                elig = gkg[gkg['remaining_cap'] > 0].copy()
                if elig.empty:
                    break
                elig = elig.sort_values(['rem','remaining_cap'], ascending=[False, False])
                for idx, row in elig.iterrows():
                    if left == 0: break
                    gkg.at[idx,'floor'] += 1
                    left -= 1

            for _, r in gkg.iterrows():
                out_quota_rows.append({'woreda': w,'kebele': k,'village': r['village'],
                                       'group': group,'n_target': int(r['floor']),
                                       'capacity': int(r['capacity'])})

            present_vs = set(gkg['village'].unique())
            for v in (set(villages_all) - present_vs):
                out_quota_rows.append({'woreda':w,'kebele':k,'village':v,'group':group,'n_target':0,'capacity':0})

    quotas_df = pd.DataFrame(out_quota_rows)
    return quotas_df


def to_excel_bytes(df1: pd.DataFrame, name1: str, df2: pd.DataFrame, name2: str) -> bytes:
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as w:
        df1.to_excel(w, index=False, sheet_name=name1)
        df2.to_excel(w, index=False, sheet_name=name2)
    return out.getvalue()


def sample_households_stratified_prop(roster: pd.DataFrame, sampled_villages: pd.DataFrame,
                                      kebele_nE: int, kebele_nNE: int, order_by: str, seed_base: str):
    sv = sampled_villages[["woreda","kebele","village"]].drop_duplicates().copy()
    quotas = _proportionate_allocate_per_kebele(roster, sv, kebele_nE, kebele_nNE)

    out_rows, sum_rows = [], []
    for (w,k,v), gq in quotas.groupby(['woreda','kebele','village']):
        sub = roster[(roster['woreda']==w) & (roster['kebele']==k) & (roster['village']==v)].copy()
        for _, qrow in gq.iterrows():
            group = qrow['group']; n_target = int(qrow['n_target'])
            gdf = sub[sub['eligibility']==group].copy(); N = len(gdf)

            if N==0 or n_target<=0:
                sum_rows.append({'Woreda':w,'Kebele':k,'Village':v,'Group':group,
                                 'N':int(N),'n':int(n_target),'Interval':None,'Start':None,'Picked':0})
                continue

            col = (order_by or "").strip().lower()
            if col and col in gdf.columns:
                gdf = gdf.sort_values(col, kind='mergesort')
            else:
                fallback_cols = [c for c in ["head_name","hh_id"] if c in gdf.columns]
                gdf = gdf.sort_values(fallback_cols, na_position='last', kind='mergesort')

            rng = rng_for_group(seed_base, w,k,v,group)
            idxs, interval, start = _systematic_indices(N, int(n_target), rng)

            pick = gdf.iloc[idxs].copy()
            pick.insert(0, 'Sample_Order', range(1, len(pick)+1))
            pick.insert(0, 'Eligibility', group)
            pick.insert(0, 'Village', v)
            pick.insert(0, 'Kebele', k)
            pick.insert(0, 'Woreda', w)

            out_rows.append(pick[['Woreda','Kebele','Village','Eligibility','Sample_Order','hh_id','head_name','phone','other_id']])
            sum_rows.append({'Woreda':w,'Kebele':k,'Village':v,'Group':group,
                             'N':int(N),'n':int(n_target),
                             'Interval':round(interval,3) if interval else None,
                             'Start':round(float(start),3) if start is not None else None,
                             'Picked':len(pick)})

    hh_sample = (pd.concat(out_rows, ignore_index=True)
                 if out_rows else pd.DataFrame(columns=['Woreda','Kebele','Village','Eligibility','Sample_Order','hh_id','head_name','phone','other_id']))
    hh_summary = pd.DataFrame(sum_rows)

    quotas_pivot = (quotas.pivot_table(index=['woreda','kebele','village'], columns='group', values='n_target', fill_value=0).reset_index())
    quotas_pivot.columns.name = None
    quotas_pivot = quotas_pivot.rename(columns={'woreda':'Woreda','kebele':'Kebele','village':'Village'})
    return hh_sample, hh_summary, quotas_pivot

# --------------------- PDF Generation (WFP blue header) ---------------------
WFP_BLUE = colors.HexColor('#00AEEF')
WHITE = colors.white

def _draw_page_header(canvas, doc, header_title: str, header_sub: str = ""):
    canvas.saveState()
    width, height = doc.pagesize
    band_h = 1.4*cm
    canvas.setFillColor(WFP_BLUE)
    canvas.rect(0, height - band_h, width, band_h, fill=1, stroke=0)

    x_padding = 1.2*cm
    y_text = height - band_h + 0.45*cm
    x_text = x_padding

    logo_path = None
    for p in [Path('assets/wfp_logo.png'), Path('wfp_logo.png')]:
        if p.exists():
            logo_path = p
            break
    if logo_path and ImageReader:
        try:
            img = ImageReader(str(logo_path))
            img_h = band_h - 0.4*cm
            iw, ih = img.getSize()
            img_w = iw * (img_h/ih)
            canvas.drawImage(img, x_padding, height - band_h + 0.2*cm, width=img_w, height=img_h, mask='auto')
            x_text = x_padding + img_w + 0.4*cm
        except Exception:
            pass

    canvas.setFillColor(WHITE)
    canvas.setFont('Helvetica-Bold', 11)
    canvas.drawString(x_text, y_text+0.3*cm, header_title)
    if header_sub:
        canvas.setFont('Helvetica', 9)
        canvas.drawString(x_text, y_text-0.05*cm, header_sub)

    canvas.setFont('Helvetica', 8)
    canvas.drawRightString(width - 1.0*cm, height - band_h + 0.35*cm, f"Page {doc.page}")
    canvas.restoreState()


def _section_header_flowables(styles, title, subtitle=None):
    story = []
    story.append(Paragraph(f"<b>{title}</b>", styles['Heading2']))
    if subtitle:
        story.append(Paragraph(subtitle, styles['Normal']))
    story.append(Spacer(1, 0.3*cm))
    return story


def build_consolidated_pdf(hh_df: pd.DataFrame) -> bytes:
    if hh_df is None or hh_df.empty:
        return b""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.3*cm, rightMargin=1.3*cm, topMargin=2.2*cm, bottomMargin=1.2*cm)
    styles = getSampleStyleSheet()
    story = []
    gb = hh_df.groupby(['Woreda','Kebele','Village'], sort=False)
    for (w, k, v), g in gb:
        title = f"{w} / {k} / {v}"
        e_count = int((g['Eligibility'] == 'Eligible').sum())
        ne_count = int((g['Eligibility'] == 'Non-eligible').sum())
        subtitle = f"Eligible: {e_count} • Non-eligible: {ne_count} • Total: {len(g)}"
        story += _section_header_flowables(styles, title, subtitle)
        df = g[['Sample_Order','Eligibility','hh_id','head_name','phone','other_id']].copy()
        df = df.rename(columns={'Sample_Order':'#','hh_id':'HH_ID','head_name':'Head Name','phone':'Phone','other_id':'Other ID'})
        data = [list(df.columns)] + df.values.tolist()
        tbl = Table(data, repeatRows=1)
        tbl.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,0), colors.HexColor('#e5f0ff')),
            ('GRID',(0,0),(-1,-1), 0.25, colors.grey),
            ('FONT',(0,0),(-1,0),'Helvetica-Bold'),
            ('FONTSIZE',(0,0),(-1,-1),9),
            ('ROWBACKGROUNDS',(0,1),(-1,-1), [colors.white, colors.whitesmoke])
        ]))
        story.append(tbl)
        story.append(Spacer(1, 0.6*cm))
    def _header(canvas, doc):
        _draw_page_header(canvas, doc,
                          header_title='WFP Ethiopia – Somali Region | Targeting Verification Sample',
                          header_sub='PPS → 30/30 per Kebele → Systematic HH')
    doc.build(story, onFirstPage=_header, onLaterPages=_header)
    return buf.getvalue()


def build_per_unit_zip(hh_df: pd.DataFrame) -> bytes:
    if hh_df is None or hh_df.empty:
        return b""
    memzip = io.BytesIO()
    with zipfile.ZipFile(memzip, 'w') as z:
        styles = getSampleStyleSheet()
        for (w,k,v), g in hh_df.groupby(['Woreda','Kebele','Village'], sort=False):
            buf = io.BytesIO()
            doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.3*cm, rightMargin=1.3*cm, topMargin=2.2*cm, bottomMargin=1.2*cm)
            story = []
            title = f"{w} / {k} / {v}"
            e_count = int((g['Eligibility'] == 'Eligible').sum())
            ne_count = int((g['Eligibility'] == 'Non-eligible').sum())
            subtitle = f"Eligible: {e_count} • Non-eligible: {ne_count} • Total: {len(g)}"
            story += _section_header_flowables(styles, title, subtitle)
            df = g[['Sample_Order','Eligibility','hh_id','head_name','phone','other_id']].copy()
            df = df.rename(columns={'Sample_Order':'#','hh_id':'HH_ID','head_name':'Head Name','phone':'Phone','other_id':'Other ID'})
            data = [list(df.columns)] + df.values.tolist()
            tbl = Table(data, repeatRows=1)
            tbl.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,0), colors.HexColor('#e5f0ff')),
                ('GRID',(0,0),(-1,-1), 0.25, colors.grey),
                ('FONT',(0,0),(-1,0),'Helvetica-Bold'),
                ('FONTSIZE',(0,0),(-1,-1),9),
                ('ROWBACKGROUNDS',(0,1),(-1,-1), [colors.white, colors.whitesmoke])
            ]))
            story.append(tbl)
            def _header(canvas, doc, w=w, k=k, v=v):
                _draw_page_header(canvas, doc,
                                  header_title='WFP Ethiopia – Somali Region | Targeting Verification Sample',
                                  header_sub=f'{w} / {k} / {v}')
            doc.build(story, onFirstPage=_header, onLaterPages=_header)
            pdf_bytes = buf.getvalue()
            safe_w = str(w).replace('/','-')
            safe_k = str(k).replace('/','-')
            safe_v = str(v).replace('/','-')
            z.writestr(f"{safe_w}__{safe_k}__{safe_v}.pdf", pdf_bytes)
    return memzip.getvalue()

# --------------------- UI ---------------------
st.title("TargetVerify Sampler – PPS → 30/30 per Kebele → Systematic HH")
st.caption("**Hint:** PPS at village level, then per kebele **30 Eligible + 30 Non‑eligible**, proportionally split across the PPS‑sampled villages, followed by **systematic HH selection** within each village × group.")

# Sidebar Help & Guide (collapsible expander)
with st.sidebar.expander("Help & Guide", expanded=False):
    st.markdown(help_guide_md())

# Sample files download (always available)
with st.expander("📎 Sample files", expanded=False):
    if Path('sample_roster.xlsx').exists():
        st.download_button("Download sample_roster.xlsx", data=Path('sample_roster.xlsx').read_bytes(), file_name='sample_roster.xlsx')
    if Path('sample_roster.csv').exists():
        st.download_button("Download sample_roster.csv", data=Path('sample_roster.csv').read_bytes(), file_name='sample_roster.csv')

st.subheader("📥 Upload single roster (Excel/CSV)")
single_file = st.file_uploader("One file with: Woreda | Kebele | Village | Eligibility | Household Head Name [ HH_ID | Phone | Other ID ]",
                               type=["xlsx","xls","csv"])

if single_file is not None:
    try:
        roster = read_single_file(single_file)
        with st.expander("⚙️ Eligibility mapping (ensure both groups are recognized)", expanded=True):
            raw_vals = sorted(v for v in roster['eligibility'].astype(str).str.strip().str.lower().unique())
            default_eligible = build_label_sets(raw_vals)
            elig_labels = st.multiselect("Labels to treat as Eligible (others will be treated as Non-eligible)", options=raw_vals, default=default_eligible, help="Case-insensitive; use this to map your roster's labels.")
            roster = normalize_eligibility(roster, elig_labels)
            crosstab = roster.groupby(['eligibility']).size().rename('HHs').reset_index()
            st.caption("Eligibility counts after mapping")
            st.dataframe(crosstab, use_container_width=True)

        st.session_state['roster'] = roster
        st.success(f"Loaded {len(roster):,} rows, across {roster[['woreda','kebele','village']].drop_duplicates().shape[0]} distinct villages.")
        with st.expander("Roster preview (top 25)"):
            st.dataframe(roster.head(25), use_container_width=True)

        st.markdown("---")
        colA, colB = st.columns(2)
        with colA:
            pps_base = st.selectbox("PPS base (for village HHs)", ["All households","Eligible-only","Non-eligible-only"], index=0)
            dedup_names = st.checkbox("Treat duplicate head names within a village as one HH (keep first)", value=False)
        with colB:
            method = st.selectbox("PPS method", ["Systematic","Independent"], index=0)
            use_fixed_m = st.checkbox("Use fixed m for all kebeles", value=False)
            if use_fixed_m:
                fixed_m = st.number_input("Fixed m", min_value=1, max_value=30, value=2, step=1)
                m_default, threshold_n, m_large = 2, 7, 4
            else:
                m_default = st.number_input("Default m", min_value=1, max_value=30, value=2, step=1)
                threshold_n = st.number_input("If kebele has ≥ (villages)", min_value=2, max_value=1000, value=7, step=1)
                m_large = st.number_input("Use m =", min_value=1, max_value=30, value=4, step=1)
                fixed_m = m_default
        seed_base = st.text_input("Random seed (optional)", value="")

        pps_frame = build_pps_frame(roster, pps_base, dedup_names)
        with st.expander("Derived village frame for PPS (from your file)"):
            st.dataframe(pps_frame, use_container_width=True, height=300)

        if st.button("🔁 Run PPS Village Sampling", type="primary"):
            sampled_villages, diag, summary = sample_villages_pps(pps_frame, method, m_default, threshold_n, m_large, use_fixed_m, fixed_m, seed_base)
            st.session_state['sampled_villages'] = sampled_villages
            st.session_state['pps_diag'] = diag
            st.session_state['pps_summary'] = summary

        if 'sampled_villages' in st.session_state and not st.session_state['sampled_villages'].empty:
            sv = st.session_state['sampled_villages']
            st.subheader("✅ Sampled Villages")
            st.dataframe(sv, use_container_width=True, height=300)

            st.subheader("📋 Kebele Summary")
            st.dataframe(st.session_state.get('pps_summary', pd.DataFrame()), use_container_width=True, height=220)

            st.markdown("### ⬇️ Download (villages)")
            st.download_button("Sampled_Villages.csv", data=sv.to_csv(index=False).encode('utf-8'), file_name="Sampled_Villages.csv", mime="text/csv")
            if 'pps_diag' in st.session_state:
                xls_bytes = to_excel_bytes(sv, "Sampled_Villages", st.session_state['pps_diag'], "Diagnostics")
                st.download_button("Sampled_Villages.xlsx (with Diagnostics)", data=xls_bytes, file_name="Sampled_Villages.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

            st.markdown("---")
            st.subheader("🏠 Household Systematic Sampling (within PPS-sampled villages)")
            st.markdown("**Mode:** Stratified (Eligible / Non-eligible) with fixed **30 Eligible + 30 Non-eligible per kebele**.")
            adv = st.checkbox("Advanced: override 30/30 per kebele", value=False)
            if adv:
                col1, col2 = st.columns(2)
                with col1:
                    kebele_nE = st.number_input("Eligible per kebele (total)", min_value=0, max_value=9999, value=30, step=1)
                with col2:
                    kebele_nNE = st.number_input("Non-eligible per kebele (total)", min_value=0, max_value=9999, value=30, step=1)
            else:
                kebele_nE, kebele_nNE = 30, 30

            order_by = st.text_input("Order by column (for systematic skip)", value="hh_id", help="Used to sort frame before systematic selection; fallback = head_name → hh_id")
            hh_seed = st.text_input("Random seed (HH sampling, optional)", value=seed_base)

            if st.button("▶️ Run HH Sampling (30/30 per kebele)", type="primary"):
                roster_ss = st.session_state.get('roster', None)
                if roster_ss is None:
                    st.error("Roster not found in session. Please re-upload your file.")
                else:
                    hh_sample, hh_summary, quotas_view = sample_households_stratified_prop(roster_ss, sv, kebele_nE, kebele_nNE, order_by.strip().lower(), hh_seed)
                    st.session_state['hh_sample'] = hh_sample
                    st.session_state['hh_summary'] = hh_summary
                    st.session_state['hh_quotas'] = quotas_view

                    qk = quotas_view.copy()
                    if not qk.empty:
                        agg = qk.groupby(['Kebele'], as_index=False)[['Eligible','Non-eligible']].sum()
                        st.info("Per-kebele allocated totals (should be ≤ 30/30, capped by capacity):")
                        st.dataframe(agg, use_container_width=True)

        if 'hh_sample' in st.session_state and isinstance(st.session_state['hh_sample'], pd.DataFrame):
            hh_sample = st.session_state['hh_sample']
            hh_summary = st.session_state.get('hh_summary', pd.DataFrame())
            quotas_view = st.session_state.get('hh_quotas', None)

            if hh_sample.empty:
                st.warning("No households selected. Check quotas vs. availability or adjust eligibility mapping.")

            st.subheader("✅ Household Sample")
            st.dataframe(hh_sample, use_container_width=True, height=360)

            st.subheader("📈 HH Summary / Diagnostics")
            st.dataframe(hh_summary, use_container_width=True, height=240)

            if quotas_view is not None:
                with st.expander("Per-village quotas (from 30/30 per kebele)"):
                    st.dataframe(quotas_view, use_container_width=True)

            st.markdown("### ⬇️ Download (households)")
            st.download_button("HH_Sample.csv", data=hh_sample.to_csv(index=False).encode('utf-8'), file_name="HH_Sample.csv", mime="text/csv")
            st.download_button("HH_Sample.xlsx (with HH_Summary)", data=to_excel_bytes(hh_sample, "HH_Sample", hh_summary, "HH_Summary"), file_name="HH_Sample.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

            # PDF exports
            try:
                pdf_bytes = build_consolidated_pdf(hh_sample)
                if pdf_bytes:
                    st.download_button("🖨️ Consolidated PDF (all Woreda/Kebele/Village)", data=pdf_bytes, file_name="TargetVerify_Sample_Consolidated.pdf", mime="application/pdf")
                unit_zip = build_per_unit_zip(hh_sample)
                if unit_zip:
                    st.download_button("📦 PDFs per Woreda-Kebele-Village (ZIP)", data=unit_zip, file_name="TargetVerify_Sample_PDFs.zip", mime="application/zip")
            except Exception as e:
                st.warning(f"PDF export issue: {e}")

    except Exception as e:
        st.error(f"Error: {e}")
else:
    st.info("Upload a single roster file to begin.")

# Render footer
st.markdown(FOOTER_HTML, unsafe_allow_html=True)
