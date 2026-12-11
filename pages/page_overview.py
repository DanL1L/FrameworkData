import re
import streamlit as st
import plotly.graph_objects as go
import pandas as pd

from utils.state import page_header, kpi_card, kpi_row
from utils.data_loader import sursa_badge
from utils.api_bns import (
    get_pib_sinteza,
    get_ipc_mediu_anual,
    get_inflatie_ytd, get_industrie_ytd
)
from utils.api_bns_scraper import get_indicatori_cheie
from utils.api_comert_extern import get_comert_ext_bns, get_comert_ytd_bns
from data.demo_data import (
    YEARS_STR, export_vals, import_vals,
    pib_real_growth, prog_years, prog_medd, prog_imf, prog_wb,
)

# Paleta comuna pentru toate graficele Plotly
CHART_PRIMARY = "#185FA5"
CHART_SECONDARY = "#378ADD"
CHART_LIGHT = "#A8C9E8"
CHART_GRID = "#E8EEF5"
CHART_TEXT = "#444441"
CHART_FILL = "rgba(24,95,165,0.08)"

_SLOT_MAP = {
    "pib":                  0,   # PIB — crestere reala
    "inflat":               1,   # Rata inflatiei
    "industri":             2,   # Productia industriala
    "agricol":              3,   # Productia agricola
    "somaj":                4,   # Rata somajului
    "salariu":              5,   # Salariul mediu
    "export":               6,   # Export
    "import":               7,   # Import
}

_SLOT_COLOR = {
    0: "blue",    # PIB
    1: "pink",    # Inflatie
    2: "purple",  # Industrie
    3: "green",   # Agricultura
    4: "amber",   # Somaj
    5: "teal",    # Salariu
    6: "green",   # Export
    7: "blue",    # Import
}

# Logica pozitiv/negativ per slot
# True = valoarea mai mare este buna
_SLOT_POZITIV_CAND_CRESTE = {
    0: True,   # PIB mai mare = bine
    1: False,  # Inflatie mai mica = bine
    2: True,   # Productie industriala mai mare = bine
    3: True,   # Productie agricola mai mare = bine
    4: False,  # Somaj mai mic = bine
    5: True,   # Salariu mai mare = bine
    6: True,   # Export mai mare = bine
    7: None,   # Import — neutru
}


def _normalizeaza(titlu: str) -> str:
    """Elimina diacritice si pune lowercase pentru matching."""
    return (titlu.lower()
            .replace("ș","s").replace("ş","s")
            .replace("ț","t").replace("ţ","t")
            .replace("ă","a").replace("â","a")
            .replace("î","i").replace("é","e"))


def _gaseste_slot(titlu: str) -> int | None:
    """Returneaza slot-ul 0-7 pentru un titlu scraped, sau None daca nu se potriveste."""
    t = _normalizeaza(titlu)
    for fragment, slot in _SLOT_MAP.items():
        if fragment in t:
            return slot
    return None


def _is_pozitiv(valoare: str, slot: int) -> bool:
    """Calculeaza daca valoarea e pozitiva in context."""
    v = valoare.strip()
    are_plus  = v.startswith("+")
    are_minus = v.startswith("-")
    regula    = _SLOT_POZITIV_CAND_CRESTE.get(slot, True)

    if regula is None:
        return True   # neutru → verde
    if are_plus:
        return regula
    if are_minus:
        return not regula
    return True       # valoare absoluta (ex: 2381 mii) → verde

def _format_valoare(valoare):
    """Inlocuieste virgula zecimala cu punct."""
    return re.sub(r"(?<=\d),(?=\d)", ".", str(valoare))


def render():
    page_header(
        "Indicatorii Macroeconomici",
        "Sumarul principalilor indicatori · Republica Moldova",
        "BNS · BNM · Ministerul Finantelor",
        "blue"
    )

    # ── Date ────────────────────────────────────────────────────────
    result_tna = get_pib_sinteza()
    df         = result_tna["data"]
    is_live    = result_tna["live"]
    sursa_lbl  = "BNS TNA01 — live" if is_live else "BNS"

    # ── Date BNS  — Export/Import anual ──────────────────────────────
    res_ext   = get_comert_ext_bns()
    df_ext    = res_ext["data"]
    df_anual = pd.DataFrame()
    if not df_ext.empty:
        df_total = df_ext.loc[df_ext["grupa"] == "Total"].copy()
        for col in ["an", "luna_nr", "export_mil_usd", "import_mil_usd"]:
            df_total[col] = pd.to_numeric(df_total[col], errors="coerce")
        df_total = df_total.dropna(subset=["an", "luna_nr", "export_mil_usd", "import_mil_usd"])
        df_total = df_total.loc[df_total["an"].between(1900, 2100) & (df_total["an"] % 1 == 0) & df_total["luna_nr"].between(1, 12)].copy()
        df_total["an"] = df_total["an"].astype(int)
        df_anual = (df_total.groupby("an", as_index=False)
            .agg(export=("export_mil_usd", "sum"),
                 import_=("import_mil_usd", "sum"),
                 n_luni=("luna_nr", "nunique"))
            .sort_values("an").reset_index(drop=True))

    # ── Indicatori cheie  scraping  ─────────────────────────
    result_kpi  = get_indicatori_cheie()
    kpi_live    = result_kpi["live"]
    indicatori  = result_kpi["data"]

    # ── Rata inflatiei YTD (ian-xxx / ian-xxx) de pe pagina dedicata IPC ──────
    res_inflatie = get_inflatie_ytd()
    res_industrie = get_industrie_ytd()

    # st.markdown(sursa_badge(result_kpi), unsafe_allow_html=True)
    # if result_kpi.get("eroare"):
    #     st.caption(f"{result_kpi['eroare']}")
    # st.markdown("")

    # ── Export / Import YTD din BNS (prioritate maxima) ──────────────────────
    res_ytd = get_comert_ytd_bns()

    # ── Construieste grila de 8 carduri ordonata ──────────────────────────────
    # Slot-uri: [0..7], None = card gol (nu a fost gasit indicatorul)
    grila = [None] * 8

    for ind in indicatori:
        slot = _gaseste_slot(ind["titlu"])
        if slot is not None and grila[slot] is None:
            grila[slot] = {
                "titlu":   ind["titlu"],
                "valoare": ind["valoare"],
                "perioada": ind["perioada"],
                "color":   _SLOT_COLOR[slot],
                "pozitiv": _is_pozitiv(ind["valoare"], slot),
            }

    # Indicatorii cumulativi au prioritate; nu revenim la variatii lunare.
    for slot, rezultat in [(1, res_inflatie), (2, res_industrie)]:
        grila[slot] = {
            "titlu": rezultat["titlu"],
            "valoare": rezultat["valoare"],
            "perioada": rezultat["perioada"],
            "color": _SLOT_COLOR[slot],
            "pozitiv": _is_pozitiv(rezultat["valoare"], slot) if rezultat["live"] else True,
        }

    # Suprascrie Export/Import cu date BNS YTD daca sunt disponibile
    if res_ytd["live"]:
        grila[6] = {
            "titlu":    "Export marfuri",
            "valoare":  f"{res_ytd['exp_delta']:+,.0f} mil. EUR",
            "perioada": f"{res_ytd['exp_pct']:+.1f}% · {res_ytd['perioada']}",
            "color":    _SLOT_COLOR[6],
            "pozitiv":  res_ytd["exp_delta"] > 0,
        }
        grila[7] = {
            "titlu":    "Import marfuri",
            "valoare":  f"{res_ytd['imp_delta']:+,.0f} mil. EUR",
            "perioada": f"{res_ytd['imp_pct']:+.1f}% · {res_ytd['perioada']}",
            "color":    _SLOT_COLOR[7],
            "pozitiv":  True,
        }

    # Fallback pentru slot-uri goale (indicatorul nu a fost scraped)
    _FALLBACK_SLOT = {
        0: ("PIB",                "+2.4%",        "Anul 2025 / Anul 2024"),
        1: ("Rata inflatiei",     "+1.8%",        "apr. 2026 / mar. 2026"),
        2: ("Productia industr.", "N/A",          ""),
        3: ("Productia agricola", "+8.5%",        "ian.-mar. 2026"),
        4: ("Rata somajului",     "2.9%",         "Trim. IV 2025"),
        5: ("Salariul mediu",     "16 355,1 lei", "Trim. IV 2025"),
        6: ("Export",             "+10.2%",       "ian.-mar. 2026 / ian.-mar. 2025"),
        7: ("Import",             "+12.7%",       "ian.-mar. 2026 / ian.-mar. 2025"),
    }
    for slot, (titlu, valoare, perioada) in _FALLBACK_SLOT.items():
        if grila[slot] is None:
            grila[slot] = {
                "titlu":   titlu,
                "valoare": valoare,
                "perioada": perioada,
                "color":   _SLOT_COLOR[slot],
                "pozitiv": _is_pozitiv(valoare, slot),
            }

    # ── KPI row 1: PIB | Inflatie | Industrie | Agricultura ───────────────────
    # ── KPI row 1: PIB | Inflatie | Industrie | Agricultura ──
    kpi_row([
        kpi_card(
            grila[i]["titlu"],
            _format_valoare(grila[i]["valoare"]),
            "",
            grila[i]["perioada"],
            grila[i]["pozitiv"],
            grila[i]["color"],
        )
        for i in range(4)
    ])

    # ── KPI row 2: Somaj | Salariu | Export | Import ──
    kpi_row([
        kpi_card(
            grila[i]["titlu"],
            _format_valoare(grila[i]["valoare"]),
            "",
            grila[i]["perioada"],
            grila[i]["pozitiv"],
            grila[i]["color"],
        )
        for i in range(4, 8)
    ])

    YEARS_BNS = [str(int(a)) for a in df["an"]] if not df.empty else []

    def _layout(h=280):
        return dict(
            height=h, paper_bgcolor="white", plot_bgcolor="white",
            font=dict(family="IBM Plex Sans", size=11, color=CHART_TEXT),
            margin=dict(l=10, r=10, t=10, b=10), showlegend=False,
            xaxis=dict(type="category", showgrid=False, linecolor=CHART_GRID, tickfont=dict(size=10)),
            yaxis=dict(gridcolor=CHART_GRID, tickfont=dict(size=10), zeroline=False),
        )

    # ── Grafice ───────────────────────────────────────────────────────────────
    col1, col2 = st.columns(2)

    with col1:
        if df.empty:
            st.warning("Date BNS TNA01 indisponibile.")
        else:
            st.markdown('<div class="chart-card"><div class="chart-card-title">PIB preturi curente (mld. USD)</div>', unsafe_allow_html=True)
            pib_mld_vals = (df["pib_mii_usd"] / 1_000_000).round(3).tolist()
            colors_pib = CHART_PRIMARY
            fig1 = go.Figure(go.Bar(
                x=YEARS_BNS, y=pib_mld_vals,
                marker_color=colors_pib, opacity=0.88,
                text=[f"{v:.2f}" for v in pib_mld_vals],
                textposition="outside",
                textfont=dict(size=9, color=CHART_TEXT),
                hovertemplate="<b>%{x}</b>: %{y:.2f} mld. USD<extra></extra>",
            ))
            fig1.update_layout(**{**_layout(), "yaxis": dict(
                gridcolor=CHART_GRID, tickfont=dict(size=10), zeroline=False, title="mld. USD"
            )})
            st.plotly_chart(fig1, use_container_width=True, config={"displayModeBar": False})
            # st.markdown(f'<div class="chart-source">Sursa: {sursa_lbl}</div></div>', unsafe_allow_html=True)

    with col2:
        if df.empty:
            st.warning("Date BNS TNA01 indisponibile.")
        else:
            st.markdown('<div class="chart-card"><div class="chart-card-title">PIB pe locuitor, preturi curente (USD)</div>', unsafe_allow_html=True)
            pc_vals = df["pib_pc_usd"].tolist()
            fig2 = go.Figure(go.Scatter(
                x=YEARS_BNS, y=pc_vals,
                mode="lines+markers",
                line=dict(color=CHART_PRIMARY, width=2.5),
                marker=dict(size=6, color=CHART_PRIMARY),
                fill="tozeroy", fillcolor=CHART_FILL,
                hovertemplate="<b>%{x}</b>: %{y:,.0f} USD<extra></extra>",
            ))
            fig2.update_layout(**{**_layout(), "yaxis": dict(
                gridcolor=CHART_GRID, tickfont=dict(size=10), zeroline=False, title="USD"
            )})
            st.plotly_chart(fig2, use_container_width=True, config={"displayModeBar": False})
            # st.markdown(f'<div class="chart-source">Sursa: {sursa_lbl}</div></div>', unsafe_allow_html=True)

    col3, col4 = st.columns(2)

    with col3:
        @st.fragment(run_every="3600s")
        def render_ipc_anual():
            st.markdown(
                '<div class="chart-card"><div class="chart-card-title">'
                'IPC mediu anual (%)</div>', unsafe_allow_html=True
            )
            res_ipc = get_ipc_mediu_anual(an_start=2019)
            df_ipc = res_ipc["data"]

            if df_ipc.empty:
                st.warning("Datele IPC sunt temporar indisponibile.")
                st.caption(res_ipc.get("eroare") or "")
            else:
                df_ipc = df_ipc.sort_values("an")
                ani_ipc = df_ipc["an"].astype(str).tolist()
                ipc_vals = df_ipc["inflatie_medie"].tolist()
                fig3 = go.Figure(go.Bar(
                    x=ani_ipc, y=ipc_vals,
                    marker_color=CHART_PRIMARY, opacity=0.88,
                    text=[f"{v:.2f}%" for v in ipc_vals],
                    textposition="outside",
                    textfont=dict(size=9, color=CHART_TEXT),
                    hovertemplate="<b>%{x}</b>: %{y:.2f}%<extra></extra>",
                ))
                fig3.update_layout(**{**_layout(), "yaxis": dict(
                    gridcolor=CHART_GRID, tickfont=dict(size=10),
                    title="%", zeroline=True,
                    range=[min(0, min(ipc_vals)*1.2), max(1, max(ipc_vals)*1.2)]
                )})
                st.plotly_chart(fig3, use_container_width=True,
                                config={"displayModeBar": False}, key="ipc_anual_bns")
                st.caption(f"Sursa: {res_ipc.get('sursa', 'BNS')} · Preluat: {res_ipc.get('ts', '')}")
            st.markdown('</div>', unsafe_allow_html=True)

        render_ipc_anual()

    with col4:
        st.markdown('<div class="chart-card"><div class="chart-card-title">Export și Import (mil. USD)</div>', unsafe_allow_html=True)
        fig4 = go.Figure()
        if not df_anual.empty:
            ani_str = df_anual["an"].astype(int).astype(str).tolist()
            exp_list = df_anual["export"].tolist()
            imp_list = df_anual["import_"].tolist()
            luni = df_anual["n_luni"].tolist()
            # Pozitii numerice explicite: evita interpretarea anilor ca date.
            pozitii = list(range(len(ani_str)))
            for nume, valori, culoare in [
                ("Export", exp_list, CHART_PRIMARY),
                ("Import", imp_list, CHART_SECONDARY),
            ]:
                fig4.add_trace(go.Bar(
                    name=nume, x=pozitii, y=valori,
                    customdata=ani_str,
                    marker_color=culoare,
                    marker_opacity=[0.45 if n < 12 else 0.88 for n in luni],
                    hovertemplate=nume + " <b>%{customdata}</b>: %{y:,.0f} mil. USD<extra></extra>",
                ))
            etichete = [f"{an}*" if n < 12 else an for an, n in zip(ani_str, luni)]
        else:
            ani_str = [str(an) for an in YEARS_STR]
            pozitii = list(range(len(ani_str)))
            etichete = ani_str
            luni = []
            fig4.add_trace(go.Bar(name="Export", x=pozitii, y=export_vals,
                                  customdata=ani_str, marker_color=CHART_PRIMARY,
                                  hovertemplate="Export %{customdata}: %{y:,.0f}<extra></extra>"))
            fig4.add_trace(go.Bar(name="Import", x=pozitii, y=import_vals,
                                  customdata=ani_str, marker_color=CHART_SECONDARY,
                                  hovertemplate="Import %{customdata}: %{y:,.0f}<extra></extra>"))
        fig4.update_layout(**{
            **_layout(),
            "barmode": "group", "bargap": 0.25, "bargroupgap": 0.08,
            "showlegend": True,
            "xaxis": dict(type="linear", tickmode="array", tickvals=pozitii,
                          ticktext=etichete, range=[-0.6, len(pozitii)-0.4],
                          showgrid=False, linecolor=CHART_GRID, tickfont=dict(size=10)),
            "yaxis": dict(gridcolor=CHART_GRID, rangemode="tozero", zeroline=False),
            "legend": dict(orientation="h", y=1.05, x=0, font=dict(size=10)),
        })
        st.plotly_chart(fig4, use_container_width=True,
                        config={"displayModeBar": False}, key="chart_comert_anual")
        st.markdown('</div>', unsafe_allow_html=True)
    st.markdown("---")
    ts_scraper = result_kpi.get("ts", "")
    live_str   = "live" if kpi_live else "fallback"
    st.markdown(
        f'<p style="font-size:10px;color:#b4b2a9;font-family:IBM Plex Mono,monospace">'
        f'Sursa de date: statistica.gov.md ({live_str}) · actualizat: {ts_scraper} · '
        f'BNS  '
        f'Platforma MEDD — Directia Analiza si Prognoza Macroeconomica.</p>',
        unsafe_allow_html=True
    )