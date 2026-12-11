
"""
BNM API Integration
========================================================
Integrarea datelor statistice ale Bancii Nationale
a Moldovei.

Surse:
1. BNM REST API - JSON
2. BNM BDI - HTTP POST / AJAX / HTML

Documentatie:
https://www.bnm.md/ro/content/date-statistice-json

Baza de date interactiva:
https://www.bnm.md/bdi/

Mecanismul BDI este adaptat din R/11_bnm.R.
========================================================
"""

import re
import requests
import pandas as pd
import streamlit as st

from datetime import datetime, timedelta
from pathlib import Path
from bs4 import BeautifulSoup
from urllib.parse import urljoin


# =====================================================
# 1. CONFIGURARE GENERALA
# =====================================================

BNM_BASE = "https://www.bnm.md/ro"
BNM_BDI_BASE = "https://www.bnm.md"

TIMEOUT = 15
BNM_BDI_TIMEOUT = 90

CACHE_REST = 86400
CACHE_CURS = 1800
CACHE_BDI = 3600


# =====================================================
# 2. RAPOARTE BNM BDI
# =====================================================

BNM_DBP17 = (
    f"{BNM_BDI_BASE}/bdi/pages/reports/"
    "dbp/DBP17.xhtml?id=0&lang=ro"
)

BNM_DBP4 = (
    f"{BNM_BDI_BASE}/bdi/pages/reports/"
    "dbp/DBP4.xhtml?id=0&lang=ro"
)


# =====================================================
# 3. CONFIGURARE CACHE LOCAL
# =====================================================

PROJECT_DIR = Path(__file__).resolve().parent.parent

CACHE_DIR = PROJECT_DIR / "data" / "cache" / "bnm"


def _save_cache(df: pd.DataFrame, name: str):
    """
    Salveaza ultimele date oficiale disponibile.
    """

    if df.empty:
        return

    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)

        path = CACHE_DIR / f"{name}.csv"
        temp_path = CACHE_DIR / f"{name}.tmp"

        df.to_csv(
            temp_path,
            index=False,
            encoding="utf-8-sig"
        )

        temp_path.replace(path)

    except Exception:
        # O eroare de salvare nu trebuie sa blocheze
        # returnarea datelor oficiale descarcate.
        pass


def _load_cache(
    name: str,
    date_columns=None,
    columns=None
) -> pd.DataFrame:
    """
    Citeste ultimele date oficiale salvate local.
    """

    path = CACHE_DIR / f"{name}.csv"

    if not path.exists():
        return pd.DataFrame(columns=columns)

    try:
        df = pd.read_csv(
            path,
            encoding="utf-8-sig"
        )

        for col in date_columns or []:

            if col in df.columns:
                df[col] = pd.to_datetime(
                    df[col],
                    errors="coerce"
                )

        if columns and not set(columns).issubset(df.columns):
            return pd.DataFrame(columns=columns)

        return df

    except Exception:
        return pd.DataFrame(columns=columns)


# =====================================================
# 4. FUNCTIE GENERALA REST API
# =====================================================

def _get_json(endpoint: str, params=None) -> pd.DataFrame:
    """
    Executa o cerere GET catre BNM REST API.
    """

    url = f"{BNM_BASE}/{endpoint.lstrip('/')}"

    response = requests.get(
        url,
        params=params or {"mode": "2"},
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json"
        },
        timeout=TIMEOUT
    )

    response.raise_for_status()

    data = response.json()

    if not isinstance(data, list) or not data:
        raise ValueError(
            f"BNM: raspuns JSON invalid pentru {endpoint}"
        )

    df = pd.DataFrame(data)

    if df.empty:
        raise ValueError(
            f"BNM: nu exista date pentru {endpoint}"
        )

    return df


def _get_rest_series(
    endpoint: str,
    cache_name: str,
    expected_columns: list
) -> pd.DataFrame:
    """
    Preia o serie REST, valideaza structura si
    foloseste cache-ul oficial in caz de eroare.
    """

    try:

        df = _get_json(
            endpoint,
            params={"mode": "2"}
        )

        df.columns = [
            str(c).strip().lower()
            for c in df.columns
        ]

        missing = set(expected_columns) - set(df.columns)

        if missing:
            raise ValueError(
                f"Coloane lipsa: {sorted(missing)}"
            )

        df["date"] = pd.to_datetime(
            df["date"],
            dayfirst=True,
            errors="coerce"
        )

        numeric_columns = [
            c for c in expected_columns
            if c != "date"
        ]

        for col in numeric_columns:

            df[col] = pd.to_numeric(
                df[col],
                errors="coerce"
            )

        df = (
            df.dropna(subset=["date"])
              .dropna(
                  subset=numeric_columns,
                  how="all"
              )
              .sort_values("date")
              .drop_duplicates(
                  subset=["date"],
                  keep="last"
              )
              .reset_index(drop=True)
        )

        if df.empty:
            raise ValueError(
                "BNM: nu exista observatii valide."
            )

        _save_cache(df, cache_name)

        df.attrs["live"] = True
        df.attrs["sursa"] = "BNM"
        df.attrs["eroare"] = ""
        df.attrs["ts"] = datetime.now().isoformat()

        return df

    except Exception as e:

        df = _load_cache(
            cache_name,
            date_columns=["date"],
            columns=expected_columns
        )

        df.attrs["live"] = False
        df.attrs["sursa"] = (
            "Cache local BNM"
            if not df.empty
            else "Indisponibil"
        )
        df.attrs["eroare"] = str(e)

        return df


# =====================================================
# 5. CURSUL VALUTAR OFICIAL
# =====================================================

@st.cache_data(
    ttl=CACHE_CURS,
    show_spinner=False
)
def get_curs_oficial(
    valuta: str = "EUR",
    zile: int = 90
) -> pd.DataFrame:
    """
    Cursul oficial BNM pentru o valuta,
    pentru ultimele N zile.
    """

    valuta = valuta.upper().strip()

    if not re.fullmatch(r"[A-Z]{3}", valuta):
        raise ValueError("Cod valutar invalid.")

    if zile < 1:
        raise ValueError("Numarul de zile trebuie sa fie pozitiv.")

    data_fin = datetime.today()
    data_inc = data_fin - timedelta(days=zile)

    value_col = f"{valuta}_MDL"
    cache_name = f"curs_{valuta}"

    try:

        df = _get_json(
            "export-official-exchange-rates",
            params={
                "date_from": data_inc.strftime("%d.%m.%Y"),
                "date_to": data_fin.strftime("%d.%m.%Y"),
                "currency": valuta,
                "mode": "2"
            }
        )

        df.columns = [
            str(c).strip().lower()
            for c in df.columns
        ]

        if not {"date", "value"}.issubset(df.columns):
            raise ValueError(
                "Structura cursului valutar este invalida."
            )

        df["date"] = pd.to_datetime(
            df["date"],
            dayfirst=True,
            errors="coerce"
        )

        df["value"] = pd.to_numeric(
            df["value"],
            errors="coerce"
        )

        df = df.rename(
            columns={
                "date": "data",
                "value": value_col
            }
        )

        df = (
            df[["data", value_col]]
            .dropna()
            .sort_values("data")
            .reset_index(drop=True)
        )

        if df.empty:
            raise ValueError(
                "Nu exista date valutare valide."
            )

        # Pastram istoricul oficial deja descarcat
        df_old = _load_cache(
            cache_name,
            date_columns=["data"],
            columns=["data", value_col]
        )

        df_cache = (
            pd.concat(
                [df_old, df],
                ignore_index=True
            )
            .dropna(subset=["data", value_col])
            .drop_duplicates(
                subset=["data"],
                keep="last"
            )
            .sort_values("data")
        )

        _save_cache(df_cache, cache_name)

        df.attrs["live"] = True
        df.attrs["sursa"] = "BNM"
        df.attrs["eroare"] = ""

        return df

    except Exception as e:

        df = _load_cache(
            cache_name,
            date_columns=["data"],
            columns=["data", value_col]
        )

        if not df.empty:

            df = df[
                df["data"].between(
                    pd.Timestamp(data_inc.date()),
                    pd.Timestamp(data_fin.date())
                )
            ].copy()

        df.attrs["live"] = False
        df.attrs["sursa"] = (
            "Cache local BNM"
            if not df.empty
            else "Indisponibil"
        )
        df.attrs["eroare"] = str(e)

        return df


# =====================================================
# 6. RATA DE BAZA BNM
# =====================================================

@st.cache_data(
    ttl=CACHE_REST,
    show_spinner=False
)
def get_rata_bnm() -> pd.DataFrame:
    """
    Istoricul ratei de baza a BNM.
    """

    return _get_rest_series(
        endpoint="export-monetary-policy-rate",
        cache_name="rata_bnm",
        expected_columns=[
            "date",
            "rate",
            "change"
        ]
    )


# =====================================================
# 7. REZERVELE INTERNATIONALE
# =====================================================

@st.cache_data(
    ttl=CACHE_REST,
    show_spinner=False
)
def get_rezerve() -> pd.DataFrame:
    """
    Rezervele internationale BNM.
    Valori lunare, milioane USD.
    """

    return _get_rest_series(
        endpoint="export-international-reserves",
        cache_name="rezerve",
        expected_columns=[
            "date",
            "total_mil_usd"
        ]
    )


# =====================================================
# 8. AGREGATE MONETARE
# =====================================================

@st.cache_data(
    ttl=CACHE_REST,
    show_spinner=False
)
def get_agregate_monetare() -> pd.DataFrame:
    """
    Agregatele monetare M0, M1, M2, M3.
    Valori lunare, milioane MDL.
    """

    return _get_rest_series(
        endpoint="export-monetary-aggregates",
        cache_name="agregate_monetare",
        expected_columns=[
            "date",
            "m0",
            "m1",
            "m2",
            "m3"
        ]
    )


# =====================================================
# 9. RATELE DOBANZILOR
# =====================================================

@st.cache_data(
    ttl=CACHE_REST,
    show_spinner=False
)
def get_dobanzi() -> pd.DataFrame:
    """
    Ratele dobanzilor la credite si depozite.
    """

    return _get_rest_series(
        endpoint="export-interest-rates",
        cache_name="dobanzi",
        expected_columns=[
            "date",
            "rata_credite",
            "rata_depozite"
        ]
    )


# =====================================================
# 10. BNM BDI - GENERAREA RAPORTULUI
# Adaptare din R/11_bnm.R
# =====================================================

def bdi_genereaza(
    url: str,
    campuri: dict
) -> str:
    """
    Genereaza un raport din baza de date interactiva BNM.

    Etape:
    1. Initializarea sesiunii HTTP.
    2. Transmiterea cererii AJAX POST.
    3. Identificarea raportului HTML temporar.
    4. Descarcarea raportului.
    """

    payload = {

        "javax.faces.partial.ajax": "true",

        "javax.faces.source": "downloadReport",

        "javax.faces.partial.execute": "@all",

        "javax.faces.partial.render":
            "input iFrameContent iReportParams",

        "downloadReport": "downloadReport",

        "f_content": "f_content",

        "paramId": "",

        "paramIdTest": "?id=0&lang=ro",

        "report-tabview-comm_activeIndex": "0",

        "javax.faces.ViewState": "stateless"
    }

    payload.update(campuri)

    headers = {
        "Faces-Request": "partial/ajax",
        "X-Requested-With": "XMLHttpRequest",
        "User-Agent": "Mozilla/5.0",
        "Referer": url,
        "Origin": BNM_BDI_BASE
    }

    with requests.Session() as session:

        session.headers.update({
            "User-Agent": "Mozilla/5.0"
        })

        # Generarea raportului
        response = session.post(
            url,
            data=payload,
            headers=headers,
            timeout=BNM_BDI_TIMEOUT
        )

        response.raise_for_status()

        # Identificarea raportului temporar
        match = re.search(
            r"""/bdi/pages/user/www/we/temp/[^"' ]+\.html""",
            response.text
        )

        if not match:

            raise RuntimeError(
                "BNM BDI nu a generat raportul. "
                "Verificati parametrii formularului "
                "sau structura paginii."
            )

        report_url = urljoin(
            BNM_BDI_BASE,
            match.group(0)
        )

        # Descarcarea raportului HTML
        report = session.get(
            report_url,
            timeout=BNM_BDI_TIMEOUT
        )

        report.raise_for_status()

        return report.text


# =====================================================
# 11. BNM BDI - CURATAREA CELULELOR
# =====================================================

def bdi_curata(value) -> str:
    """
    Curata spatiile si caracterele speciale HTML.
    """

    value = str(value)

    value = (
        value.replace("\xa0", " ")
             .replace("\u202f", " ")
             .replace("&nbsp;", " ")
             .replace("&amp;", "&")
             .replace("&quot;", '"')
    )

    value = re.sub(
        r"\s+",
        " ",
        value
    )

    return value.strip()


# =====================================================
# 12. BNM BDI - EXTRAGEREA RANDURILOR HTML
# =====================================================

def bdi_randuri(html: str) -> list:
    """
    Extrage randurile din tabelul HTML BNM.

    Echivalentul functiei bdi_randuri() din R.
    """

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    table = soup.find(
        "table",
        id="__bookmark_1"
    )

    if table is None:

        raise RuntimeError(
            "Raportul BDI nu contine "
            "tabelul __bookmark_1."
        )

    rows = []

    for tr in table.find_all("tr"):

        # Evitam randurile din eventuale tabele imbricate
        if tr.find_parent("table") is not table:
            continue

        cells = []

        for td in tr.find_all(
            ["td", "th"],
            recursive=False
        ):

            # Eliminarea elementelor ascunse
            for hidden in td.select(
                '[style*="display: none"],'
                '[style*="display:none"]'
            ):

                hidden.decompose()

            value = td.get_text(
                separator=" ",
                strip=True
            )

            value = bdi_curata(value)

            cells.append(value)

        if cells:
            rows.append(cells)

    if not rows:

        raise RuntimeError(
            "Tabelul BNM nu contine randuri."
        )

    return rows


# =====================================================
# 13. BNM BDI - FUNCTIE GENERALA RAPORT
# =====================================================

def bdi_raport(
    url: str,
    campuri: dict
) -> list:
    """
    Genereaza raportul BNM si returneaza
    randurile tabelului HTML.
    """

    html = bdi_genereaza(
        url,
        campuri
    )

    return bdi_randuri(html)


# =====================================================
# 14. BNM BDI - CONVERSIE NUMERICA
# =====================================================

def numar_bdi(value):
    """
    Converteste valorile numerice BDI.

    Formatul numeric urmeaza implementarea R:
    virgula = separator de mii
    punct = separator zecimal

    Exemple:
        1,234.56 -> 1234.56
        895.3    -> 895.3
        -        -> NaN
    """

    value = str(value).strip()

    value = (
        value.replace(",", "")
             .replace("\xa0", "")
             .replace("\u202f", "")
             .replace(" ", "")
             .replace("−", "-")
    )

    if value.startswith("(") and value.endswith(")"):
        value = "-" + value[1:-1]

    return pd.to_numeric(
        value,
        errors="coerce"
    )


# =====================================================
# 15. BNM BDI - IDENTIFICAREA LUNILOR
# =====================================================

LUNI_BDI = {
    "ian": 1,
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "mai": 5,
    "may": 5,
    "iun": 6,
    "jun": 6,
    "iul": 7,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "noi": 11,
    "nov": 11,
    "dec": 12
}


def bdi_luna(value):
    """
    Transforma denumirea lunii in numarul lunii.
    """

    value = str(value).strip().lower()

    value = value.translate(
        str.maketrans(
            "ăâîșşțţ",
            "aaisstt"
        )
    )

    value = value.replace(".", "")

    return LUNI_BDI.get(value[:3])


# =====================================================
# 16. BNM BDI - IDENTIFICAREA TRIMESTRELOR
# =====================================================

TRIMESTRE_BDI = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4
}


def bdi_trimestru(value):
    """
    Identifica numarul trimestrului.

    Exemple:
        T1
        Q1
        I
        Trimestrul I
        Trim. II
    """

    value = str(value).strip().upper()

    value = re.sub(
        r"^(TRIMESTRUL|TRIMESTRU|TRIM\.?|T|Q)\s*",
        "",
        value
    )

    return TRIMESTRE_BDI.get(value.strip())


# =====================================================
# 17. BNM BDI - ANTET LUNAR
# =====================================================

def antet_lunar(randuri: list) -> dict:
    """
    Identifica perioadele lunare din raport.

    Exemple:
        Ianuarie 2025
        Ian. 2025
        01.2025
    """

    for pozitie, rand in enumerate(randuri):

        coloane = []
        luni = []
        ani = []

        for idx, celula in enumerate(rand):

            celula = bdi_curata(celula)

            match_numeric = re.fullmatch(
                r"(0?[1-9]|1[0-2])\.(\d{4})",
                celula
            )

            if match_numeric:

                coloane.append(idx)
                luni.append(int(match_numeric.group(1)))
                ani.append(int(match_numeric.group(2)))

                continue

            match_text = re.fullmatch(
                r"([^\W\d_]+)\.?\s+(\d{4})",
                celula
            )

            if match_text:

                luna = bdi_luna(
                    match_text.group(1)
                )

                if luna is not None:

                    coloane.append(idx)
                    luni.append(luna)
                    ani.append(
                        int(match_text.group(2))
                    )

        if coloane:

            return {
                "pozitie": pozitie,
                "coloane": coloane,
                "luni": luni,
                "ani": ani
            }

    raise RuntimeError(
        "Raportul BDI nu contine "
        "un antet lunar recunoscut."
    )


# =====================================================
# 18. BNM BDI - ANTET TRIMESTRIAL
# =====================================================

def antet_trimestrial(randuri: list) -> dict:
    """
    Identifica perioadele trimestriale din raport.

    Formate acceptate:
        T1 2025
        Q1 2025
        I 2025
        Trim. I 2025
        2025 T1
        2025-I

    Pentru antete cu ani si trimestre pe randuri
    separate este necesar un parser suplimentar.
    """

    pattern = (
        r"(?:TRIMESTRUL|TRIMESTRU|TRIM\.?|T|Q)?"
        r"\s*(IV|III|II|I|[1-4])"
    )

    for pozitie, rand in enumerate(randuri):

        coloane = []
        trimestre = []
        ani = []

        for idx, celula in enumerate(rand):

            celula = bdi_curata(celula).upper()

            match = re.fullmatch(
                rf"{pattern}[\s./-]+(\d{{4}})",
                celula
            )

            if match:

                trimestru = TRIMESTRE_BDI.get(
                    match.group(1)
                )

                an = int(match.group(2))

            else:

                match = re.fullmatch(
                    rf"(\d{{4}})[\s./-]+{pattern}",
                    celula
                )

                if not match:
                    continue

                an = int(match.group(1))

                trimestru = TRIMESTRE_BDI.get(
                    match.group(2)
                )

            if trimestru is not None:

                coloane.append(idx)
                trimestre.append(trimestru)
                ani.append(an)

        if coloane:

            return {
                "pozitie": pozitie,
                "coloane": coloane,
                "trimestre": trimestre,
                "ani": ani
            }

    raise RuntimeError(
        "Raportul BDI nu contine "
        "un antet trimestrial recunoscut."
    )


# =====================================================
# 19. BNM BDI - TEST RAPORT TRANSFERURI DBP4
# =====================================================

def test_bdi(an_start: int = 2025) -> dict:
    """
    Testeaza mecanismul BDI folosind parametrii
    raportului DBP4 din implementarea R.
    """

    try:

        randuri = bdi_raport(
            BNM_DBP4,
            {
                "treeMenu_selection": "0_4_6",
                "treeMenu_scrollState": "0,0",

                "itemTree_selection":
                    "0,1,2,2_0,2_1,2_2",

                "itemTree_scrollState": "0,0",

                "yearBeg_focus": "",
                "yearBeg_input": str(an_start),

                "yearEnd_focus": "",
                "yearEnd_input":
                    str(datetime.now().year),

                "periodicity_focus": "",
                "periodicity_input": "1",

                "months_focus": "",
                "months": [
                    str(i)
                    for i in range(1, 13)
                ],

                "quarters_focus": "",
                "quarters": [
                    str(i)
                    for i in range(1, 5)
                ]
            }
        )

        antet = antet_lunar(randuri)

        total_intrari = next(
            (
                rand for rand in randuri
                if any(
                    celula.startswith("Total intr")
                    for celula in rand
                )
            ),
            None
        )

        if total_intrari is None:
            raise RuntimeError(
                "Randul Total intrari nu a fost identificat."
            )

        return {
            "status": "ok",
            "raport": "DBP4",
            "nr_randuri": len(randuri),
            "nr_perioade": len(antet["luni"]),
            "preview": randuri[:10],
            "ts": datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        }

    except Exception as e:

        return {
            "status": "error",
            "raport": "DBP4",
            "msg": str(e),
            "ts": datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )
        }


# =====================================================
# 20. TEST CONEXIUNE GENERALA BNM
# =====================================================

def test_bnm() -> dict:
    """
    Verifica disponibilitatea site-ului BNM.
    Nu confirma disponibilitatea tuturor endpointurilor.
    """

    try:

        response = requests.get(
            BNM_BDI_BASE,
            timeout=TIMEOUT,
            headers={
                "User-Agent": "Mozilla/5.0"
            }
        )

        response.raise_for_status()

        return {
            "status": "ok",
            "http": response.status_code,
            "ms": int(
                response.elapsed.total_seconds()
                * 1000
            ),
            "ts": datetime.now().strftime(
                "%H:%M:%S"
            )
        }

    except Exception as e:

        return {
            "status": "error",
            "msg": str(e),
            "ts": datetime.now().strftime(
                "%H:%M:%S"
            )
        }


# =====================================================
# 21. RESETAREA CACHE-ULUI STREAMLIT
# =====================================================

def clear_bnm_cache():
    """
    Forteaza reincarcarea datelor BNM
    la urmatorul apel.

    Nu sterge datele oficiale salvate local.
    """

    get_curs_oficial.clear()
    get_rata_bnm.clear()
    get_rezerve.clear()
    get_agregate_monetare.clear()
    get_dobanzi.clear()
    get_servicii_bnm.clear()

# =====================================================
# 22. COMERT INTERNATIONAL CU SERVICII - DBP17
# =====================================================
BNM_DBP17_FIELDS = {
    "treeMenu_selection": "0_4_0_0",
    "treeMenu_scrollState": "0,0",
    "paramId": "",
    "paramIdTest": "?id=0&lang=ro&utm_source=chatgpt.com",
    "yearBeg_focus": "",
    "yearBeg_input": "2010",
    "yearEnd_focus": "",
    "yearEnd_input": str(datetime.now().year),
    "periodicity_focus": "",
    "periodicity_input": "1",
    "quarters_focus": "",
    "quarters": ["1", "2", "3", "4"],
    "currency_focus": "",
    "currency_input": "1",
}

SERV_COLS = ["an", "trim_nr", "trimestru", "trim_label",
             "export_servicii_mil_eur", "import_servicii_mil_eur", "sold_servicii_mil_eur",
             "export_bunuri_mil_eur", "import_bunuri_mil_eur"]


def parse_servicii_bdi(randuri, text_raport=""):
    # Unitatea poate fi in antet, in afara tabelului.
    text = bdi_curata(text_raport + " " + " ".join(str(c) for r in randuri for c in r))
    unit = r"(?:milioane|mil\.?|million(?:s)?)\s*[:.-]?\s*(?:EUR\b|euro\b)"
    if not re.search(unit, text, re.I):
        raise ValueError("DBP17: unitatea EUR neconfirmata. Antet: " + text[:700])
    for pos, row in enumerate(randuri):
        periods = [(int(m.group(2)), int(m.group(1))) for c in row
                   if (m := re.fullmatch(r"Trimestrul\s+([1-4])\s*,?\s*(\d{4})", bdi_curata(c), re.I))]
        if periods:
            break
    else:
        raise ValueError("DBP17: antet trimestrial nerecunoscut.")
    n = len(periods)
    codes = {"1.A.b(c)": "export_servicii_mil_eur", "1.A.b(d)": "import_servicii_mil_eur",
             "1.A.a(c)": "export_bunuri_mil_eur", "1.A.a(d)": "import_bunuri_mil_eur"}
    series = {}
    for row in randuri[pos+1:]:
        if len(row) <= n:
            continue
        # Ca in R: ultimele n celule sunt valorile; antetul poate avea celule unite.
        labels = [bdi_curata(c) for c in row[:-n]]
        for code, name in codes.items():
            if any(c == code or c.startswith(code + " ") for c in labels):
                if name in series:
                    raise ValueError(f"DBP17: cod duplicat {code}")
                series[name] = [numar_bdi(c) for c in row[-n:]]
    required = ["export_servicii_mil_eur", "import_servicii_mil_eur"]
    if not all(c in series for c in required):
        raise ValueError("DBP17: lipsesc codurile 1.A.b(c) / 1.A.b(d).")
    df = pd.DataFrame({"an": [a for a, q in periods], "trim_nr": [q for a, q in periods], **series})
    df = df.dropna(subset=required).copy()
    if df.empty or df.duplicated(["an", "trim_nr"]).any() or (df[required] < 0).any().any():
        raise ValueError("DBP17: observatii invalide.")
    df["sold_servicii_mil_eur"] = df[required[0]] - df[required[1]]
    df["trimestru"] = df.trim_nr.map({1:"I",2:"II",3:"III",4:"IV"})
    df["trim_label"] = "T" + df.trim_nr.astype(str) + " " + df.an.astype(str)
    return df.reindex(columns=SERV_COLS).sort_values(["an", "trim_nr"]).reset_index(drop=True)


@st.cache_data(ttl=CACHE_BDI, show_spinner=False)
def get_servicii_bnm(an_start=2010, an_end=None):
    an_end = an_end or datetime.now().year
    try:
        config = BNM_DBP17_FIELDS.copy()
        config.update(yearBeg_input=str(an_start), yearEnd_input=str(an_end))
        html = bdi_genereaza(BNM_DBP17, config)
        soup = BeautifulSoup(html, "html.parser")
        text_raport = soup.get_text(separator=" ", strip=True)
        df = parse_servicii_bdi(bdi_randuri(html), text_raport)
        df = df[df.an.between(an_start, an_end)].copy()
        return {"data": df, "live": True, "eroare": "", "ts": datetime.now().isoformat(timespec="seconds")}
    except Exception as e:
        return {"data": pd.DataFrame(columns=SERV_COLS), "live": False, "eroare": str(e), "ts": "N/A"}

