"""Rapoarte cumulative MF; toate valorile rezultate sunt în milioane MDL."""
import re, unicodedata, calendar, hashlib, time
from datetime import date
from pathlib import Path
from io import BytesIO
from urllib.parse import urljoin, urlsplit, unquote
import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from .config_minfin import *

CACHE = Path(__file__).resolve().parents[1] / 'data' / 'cache_minfin'
COLS = ['an','luna','venituri','cheltuieli','sold','venituri_fiscale','url']

def norm(x):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',str(x).lower()) if not unicodedata.combining(c)).split())

def data_din_nume(nume):
    m = re.search(r'(\d{1,2})[._ -]+(\d{1,2}|[a-z]+)\.?[._ -]+(\d{4}|\d{2})(?!\d)',norm(unquote(nume)))
    if not m: return None
    d,l,a = m.groups(); a=int(a); a += 2000 if a<100 else 0
    l=int(l) if l.isdigit() else dict(zip('ian feb mar apr mai iun iul aug sep oct noi dec'.split(),range(1,13))).get(l[:3],0)
    try: return date(a,l,int(d))
    except ValueError: return None

def fetch(url):
    r=requests.get(url,timeout=TIMEOUT,headers={'User-Agent':'Mozilla/5.0'}); r.raise_for_status(); return r.content

def catalog_html(an):
    urls=([CATALOG_CURENT] if an==date.today().year else []) + [CATALOG_AN.format(an=an)]
    errors=[]
    for url in urls:
        try: return fetch(url),url
        except requests.RequestException as e: errors.append(str(e))
    raise RuntimeError(' | '.join(errors))

def rapoarte_bpn(ani):
    rows=[]; errors=[]
    for an in sorted(set(ani)|{max(ani)+1}):
        if an>date.today().year: continue
        try: html,base=catalog_html(an)
        except Exception as e: errors.append(f'{an}: {e}'); continue
        for a in BeautifulSoup(html,'html.parser').find_all('a',href=True):
            url=urljoin(base,a['href']); name=unquote(urlsplit(url).path.rsplit('/',1)[-1]); d=data_din_nume(name)
            if not d or d.year not in ani or d.day!=calendar.monthrange(d.year,d.month)[1]: continue
            if re.search(r'raport[ _-]+bpn.*\.xlsx?$',name,re.I): tip='bpn'
            elif re.match(r'DSI',name,re.I) and name.lower().endswith(('.xls','.xlsx')): tip='interna'
            elif re.match(r'\d{2}\.\d{2}\.\d{4}',name) and name.lower().endswith(('.xls','.xlsx')): tip='externa'
            else: continue
            rows.append(dict(an=d.year,luna=d.month,tip=tip,url=url,pagina=an))
    return pd.DataFrame(rows,columns=['an','luna','tip','url','pagina']).drop_duplicates(['tip','url']),errors

def download(url,an):
    CACHE.mkdir(parents=True,exist_ok=True); p=CACHE/(hashlib.sha256(url.encode()).hexdigest()+'.bin')
    if p.exists() and (an<date.today().year-1 or time.time()-p.stat().st_mtime<TTL): return p.read_bytes(),False
    try:
        b=fetch(url)
        if not b.startswith((b'PK',b'\xd0\xcf\x11\xe0')): raise ValueError('Răspunsul nu este Excel')
        tmp=p.with_suffix('.tmp'); tmp.write_bytes(b); tmp.replace(p); return b,False
    except Exception:
        if p.exists(): return p.read_bytes(),True
        raise

def num(x):
    s=str(x).replace(' ','').replace('\xa0','').replace('\u202f','').replace(',','.')
    v=float(s)
    if not pd.notna(v) or abs(v)==float('inf'): raise ValueError('Valoare invalidă')
    return v

def factor(unit):
    return {'mil. lei':1,'mii lei':.001,'lei':.000001}[unit]

def unitate(df):
    if UNITATE_BPN: return UNITATE_BPN
    s=' '.join(norm(x) for x in df.iloc[:15].to_numpy().ravel())
    hits=[u for u,p in [('mil. lei',r'\bmil(?:ioane)?\.?\s*lei\b'),('mii lei',r'\bmii\s*lei\b')] if re.search(p,s)]
    if len(hits)!=1: raise ValueError('Unitate BPN neconfirmată; configurați UNITATE_BPN')
    return hits[0]

def coduri_din_raport(b):
    with pd.ExcelFile(BytesIO(b)) as xl:
        sheet=next((s for s in xl.sheet_names if norm(s)=='bpn'),None)
        if sheet is None: sheet=xl.sheet_names[0]
        df=pd.read_excel(xl,sheet_name=sheet,header=None).fillna('')
    m=df.apply(lambda c:c.map(norm)); headers=[(i,j) for i,row in enumerate(m.values) for j,x in enumerate(row) if re.match(r'^cod\b',x)]
    if not headers: raise ValueError('Antet Cod absent')
    i,j=headers[0]; candidates=[k for r in range(i,min(i+4,len(m))) for k,x in enumerate(m.iloc[r]) if x.startswith('executat') and 'preced' not in x]
    if not candidates: raise ValueError('Coloana Executat absentă')
    k=candidates[0]; f=factor(unitate(df)); out={}
    for key,code in CODURI_BPN.items():
        rows=[r for r in range(i+1,len(m)) if (re.sub(r'\.0$', '', str(m.iat[r,j]).split()[0] if str(m.iat[r,j]).split() else '')==str(code) if code is not None else any(x.rstrip(':') in ETICHETE_BPN[key] for x in m.iloc[r]))]
        if not rows and key=='venituri_fiscale':
            out[key]=float('nan'); continue
        if not rows: raise ValueError(f'Rând {key} ambiguu/absent: {rows}; configurați codul')
        out[key]=num(df.iat[rows[0],k])*f
    out['sold']=out['venituri']-out['cheltuieli']; return out

def datorie_din_raport(b,tip):
    rule=REGULI_DATORIE[tip]
    if not rule: raise ValueError(f'Regulă datorie {tip} neconfigurată')
    df=pd.read_excel(BytesIO(b),sheet_name=rule['foaie'],header=None).fillna('')
    m=re.fullmatch(r'([A-Z]+)(\d+)',rule['celula'].upper()); col=0
    for c in m[1]: col=col*26+ord(c)-64
    row=int(m[2])-1
    if not any(re.search(rule['eticheta'], norm(x)) for x in df.iloc[row,:col]): raise ValueError('Etichetă datorie absentă')
    v=num(df.iat[row,col-1])*factor(rule['unitate'])
    if v<0: raise ValueError('Datorie negativă')
    return v

def fluxuri(df,pas):
    rows=[]
    for an,g in df.groupby('an'):
        g=g.set_index('luna')
        for luna in range(pas,13,pas):
            if luna not in g.index or (luna>pas and luna-pas not in g.index): continue
            r=g.loc[luna]; prev=g.loc[luna-pas] if luna>pas else None
            v=r.venituri-(prev.venituri if prev is not None else 0); c=r.cheltuieli-(prev.cheltuieli if prev is not None else 0)
            rows.append(dict(an=an,luna=luna,venituri=v,cheltuieli=c,sold=v-c,venituri_fiscale=r.venituri_fiscale-(prev.venituri_fiscale if prev is not None else 0),url=r.url))
    return pd.DataFrame(rows,columns=COLS)

@st.cache_data(ttl=TTL,show_spinner=False)
def get_minfin_data(an_start=AN_START):
    links,errors=rapoarte_bpn(list(range(an_start,date.today().year+1))); rows=[]; debt=[]
    for (tip,an,luna),g in links.groupby(['tip','an','luna']):
        if tip!='bpn' and not REGULI_DATORIE[tip]: continue
        if len(g)>1:
            if tip!='bpn': errors.append(f'{tip} {an}/{luna}: rapoarte multiple, excluse'); continue
            g=g.sort_values('pagina').tail(1)
            errors.append(f'{tip} {an}/{luna}: selectat raportul din catalogul cel mai recent')
        url=g.iloc[0].url
        try:
            b,old=download(url,an)
            if old: errors.append(f'{an}/{luna}: copie cache utilizată')
            if tip=='bpn': rows.append(dict(an=an,luna=luna,url=url,**coduri_din_raport(b)))
            else: debt.append(dict(an=an,luna=luna,tip=tip,valoare=datorie_din_raport(b,tip),url=url))
        except Exception as e: errors.append(f'{tip} {an}/{luna}: {e}')
    df=pd.DataFrame(rows,columns=COLS).sort_values(['an','luna']); d=pd.DataFrame(debt,columns=['an','luna','tip','valoare','url'])
    return dict(cumulate=df,lunar=fluxuri(df,1),trimestrial=fluxuri(df,3),anual=df[(df.luna==12)&(df.an<date.today().year)].copy(),datorie=d,erori=errors,rapoarte=links)
