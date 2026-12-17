"""
Gera a camada de roubos e furtos de celular na cidade de São Paulo a partir das
planilhas públicas da SSP-SP ("Celulares subtraídos"), nos últimos 12 meses disponíveis.

Saídas (pasta data/):
  roubos_celulares_sp_h3r9.geojson  hexágonos H3 (res. 9, ~0,1 km²) com contagens
  ocorrencias_celulares_sp_12m.csv  um ponto por boletim (lat/lon), para mapa de calor
  metadata.json / diagnostico.txt   período, totais e checagens de qualidade
"""
import io, json, re, sys, datetime as dt
from pathlib import Path
import pandas as pd, requests, h3
from regioes import coluna_regiao, coluna_municipio, completar_por_municipio, no_estado, NOMES

BASE = "https://www.ssp.sp.gov.br/assets/estatistica/transparencia/baseDados/celularesSub/CelularesSubtraidos_{ano}.xlsx"
RES = 9
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "data")
OUT.mkdir(exist_ok=True)
diag = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); diag.append(s)

def baixar(ano):
    """Lê a planilha baixada pelo workflow (raw/ANO.xlsx); se não existir, tenta baixar."""
    f = Path("raw") / f"{ano}.xlsx"
    if f.exists() and f.stat().st_size > 1_000_000:
        conteudo = f.read_bytes()
    else:
        try:
            r = requests.get(BASE.format(ano=ano), timeout=(30, 120), headers={"User-Agent": "Mozilla/5.0"})
        except requests.RequestException as e:
            log(f"{ano}: falha no download ({e.__class__.__name__}), ignorado"); return None
        if r.status_code != 200:
            log(f"{ano}: HTTP {r.status_code}, ignorado"); return None
        conteudo = r.content
    log(f"{ano}: {len(conteudo)/1e6:.1f} MB")
    xl = pd.ExcelFile(io.BytesIO(conteudo), engine="calamine")
    log(f"{ano}: abas {xl.sheet_names}")
    abas = [a for a in xl.sheet_names if a.upper().startswith("CELULAR")] or xl.sheet_names[-1:]
    df = pd.concat([pd.read_excel(xl, sheet_name=a, dtype=str) for a in abas], ignore_index=True)
    df.columns = [str(c).strip().upper() for c in df.columns]
    log(f"{ano}: {len(df)} linhas; colunas: {', '.join(df.columns)}")
    return df

def pega(df, *nomes):
    for n in nomes:
        if n in df.columns: return df[n]
    raise KeyError(f"nenhuma das colunas {nomes}")

def num(s):
    return pd.to_numeric(s.astype(str).str.strip().str.replace(",", ".", regex=False), errors="coerce")

def data(s):
    d = pd.to_datetime(s, errors="coerce", format="ISO8601")
    falt = d.isna()
    if falt.any():
        d[falt] = pd.to_datetime(s[falt], errors="coerce", dayfirst=True)
    return d

hoje = dt.date.today()
partes = [x for x in (baixar(a) for a in (hoje.year - 1, hoje.year)) if x is not None]
if not partes:
    sys.exit("nenhuma planilha disponível")
df = pd.concat(partes, ignore_index=True)

mun = pega(df, "NOME_MUNICIPIO", "CIDADE", "MUNICIPIO").astype(str).str.upper().str.strip()
log("municípios mais frequentes:", mun.value_counts().head(5).to_dict())
df["_capital"] = mun.str.fullmatch(r"S(AO|ÃO|\.)\s?PAULO")
log("linhas na capital:", int(df._capital.sum()))
# estado inteiro: município e região do local do fato (circunscrição)
df["municipio"] = coluna_municipio(df, "NOME_MUNICIPIO_CIRC", "NOME_MUNICIPIO")
df["regiao"] = coluna_regiao(df, "NOME_DEPARTAMENTO_CIRC", "NOME_DEPARTAMENTO")
log("departamentos (circunscrição):", df.get("NOME_DEPARTAMENTO_CIRC", pd.Series(dtype=str)).value_counts().head(15).to_dict())
sem = df.regiao == "outros"
log("sem região pelo departamento:", int(sem.sum()), df.loc[sem, "NOME_DEPARTAMENTO"].value_counts().head(8).to_dict())
df["regiao"] = completar_por_municipio(df.regiao, df.municipio)
log("regiões:", df.regiao.value_counts().to_dict())

rub = pega(df, "RUBRICA").astype(str).str.upper()
log("RUBRICA:", rub.value_counts().head(8).to_dict())
df["tipo"] = rub.map(lambda x: "roubo" if "ROUBO" in x else ("furto" if "FURTO" in x else None))
df = df[df.tipo.notna()]
Path("raw").mkdir(exist_ok=True)
df[[c for c in ("ANO_BO", "NUM_BO", "NOME_DELEGACIA") if c in df.columns]].drop_duplicates().to_csv("raw/bos_celular.csv", index=False)

chave = [c for c in ("ANO_BO", "NUM_BO", "NOME_DELEGACIA") if c in df.columns]
antes = len(df); df = df.drop_duplicates(subset=chave or None)
log(f"dedupe por {chave}: {antes} -> {len(df)} boletins")

df["data"] = data(pega(df, "DATA_OCORRENCIA_BO", "DATA_OCORRENCIA"))
fim = df.data.max().normalize()
ini = (fim - pd.DateOffset(months=12)) + pd.Timedelta(days=1)
df = df[(df.data >= ini) & (df.data <= fim)]
log(f"janela de 12 meses: {ini.date()} a {fim.date()} -> {len(df)} boletins")

df["lat"], df["lon"] = num(pega(df, "LATITUDE")), num(pega(df, "LONGITUDE"))
ok_estado = no_estado(df.lat, df.lon)
fora_capital = (df.regiao != "capital") & (df.municipio != "S.PAULO")
# cobertura de coordenadas por município, fora da capital
cob = (df[fora_capital].assign(com_coord=ok_estado[fora_capital])
       .groupby(["regiao", "municipio"]).agg(boletins=("com_coord", "size"), com_coordenada=("com_coord", "sum")))
cob["pct_coordenada"] = (100 * cob.com_coordenada / cob.boletins).round(1)
cob = cob.reset_index().sort_values("boletins", ascending=False)
cob["regiao_nome"] = cob.regiao.map(NOMES)
(OUT / "regioes").mkdir(exist_ok=True)
cob.to_csv(OUT / "regioes" / "cobertura_celulares.csv", index=False)
log(f"fora da capital: {int(fora_capital.sum())} boletins, {int((fora_capital & ok_estado).sum())} com coordenada no estado")
log("cobertura por região:", cob.groupby("regiao")[["boletins", "com_coordenada"]].sum().to_dict("index"))
ok = df._capital & df.lat.between(-24.1, -23.3) & df.lon.between(-46.9, -46.3) & ~((df.lat == 0) | (df.lon == 0))
log(f"capital com coordenada válida: {ok.sum()} de {int(df._capital.sum())} ({100*ok.sum()/max(1, df._capital.sum()):.1f}%)")
df["_cap"] = ok
df = df[ok | (fora_capital & ok_estado)].copy()

per = df["DESCR_PERIODO"].fillna("").astype(str).str.strip().str.upper() if "DESCR_PERIODO" in df.columns else pd.Series("", index=df.index)
log("DESCR_PERIODO:", per.value_counts().head(6).to_dict())
hora_col = next((c for c in ("HORA_OCORRENCIA", "HORA_OCORRENCIA_BO") if c in df.columns), None)
hr = df[hora_col].fillna("").astype(str).str.strip() if hora_col else pd.Series("", index=df.index)
log("amostra de horas:", hr.head(5).tolist())
# aceita "14:30", "14:30:00" ou fração do dia vinda do Excel ("0.604166")
frac = pd.to_numeric(hr, errors="coerce")
hh = pd.to_numeric(hr.str.extract(r"^(\d{1,2}):")[0], errors="coerce")
hh = hh.fillna((frac * 24).where(frac < 1))
mm = pd.to_numeric(hr.str.extract(r"^\d{1,2}:(\d{2})")[0], errors="coerce").fillna(((frac * 1440) % 60).where(frac < 1))
df["hora"] = [f"{int(h):02d}:{int(m):02d}" if pd.notna(h) else "" for h, m in zip(hh, mm.fillna(0))]
df["faixa"] = pd.cut(hh, [-1, 5, 11, 17, 23], labels=["Madrugada", "Manhã", "Tarde", "Noite"]).astype(object).where(hh.notna(), "")
df["periodo"] = per.str.title()
# sem hora no BO (comum em 2025): usa o período informado
mapa_per = {"DE MADRUGADA": "Madrugada", "PELA MANHÃ": "Manhã", "A TARDE": "Tarde", "A NOITE": "Noite"}
df["faixa"] = df["faixa"].where(df["faixa"].fillna("") != "", per.map(mapa_per)).fillna("")
df["noite"] = df["faixa"].isin(["Noite", "Madrugada"])
log("boletins com hora:", int(hh.notna().sum()), "| faixa:", df.faixa.value_counts().to_dict())
df["bairro"] = df["BAIRRO"].fillna("").astype(str).str.title() if "BAIRRO" in df.columns else ""
df["local"] = df["DESCR_SUBTIPOLOCAL"].astype(str).str.title() if "DESCR_SUBTIPOLOCAL" in df.columns else ""
df["municipio"] = df.municipio.str.title()
cols = ["lat", "lon", "tipo", "data", "hora", "faixa", "bairro", "local"]
est = df[~df._cap]
est.assign(data=est.data.dt.date)[cols + ["municipio", "regiao"]].to_csv("raw/pontos_celulares_estado.csv", index=False)
log(f"pontos fora da capital gravados: {len(est)}")
df = df[df._cap].copy()
df["h3"] = [h3.latlng_to_cell(a, b, RES) for a, b in zip(df.lat, df.lon)]

pts = df.groupby(["lat", "lon"]).size()
log(f"coordenadas com 20+ boletins: {(pts >= 20).sum()} (somam {pts[pts >= 20].sum()} boletins)")

meses = 12
g = df.groupby("h3").agg(total=("tipo", "size"),
                         roubos=("tipo", lambda s: int((s == "roubo").sum())),
                         furtos=("tipo", lambda s: int((s == "furto").sum())),
                         noite=("noite", "sum"))
df["_pt"] = df.lat.round(5).astype(str) + "," + df.lon.round(5).astype(str)
g["max_mesmo_ponto"] = df.groupby(["h3", "_pt"]).size().groupby(level=0).max()
g = g.sort_values("total", ascending=False)
g["rank_pct"] = (g.total.rank(pct=True) * 100).round(1)

feats = []
for h, r in g.iterrows():
    ring = [[round(x, 6), round(y, 6)] for y, x in h3.cell_to_boundary(h)]; ring.append(ring[0])
    feats.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
        "properties": {"h3": h, "total": int(r.total), "roubos": int(r.roubos), "furtos": int(r.furtos),
            "media_mensal": round(r.total / meses, 1), "pct_roubo": round(100 * r.roubos / r.total, 1),
            "pct_noite": round(100 * r.noite / r.total, 1),
            "pct_mesmo_ponto": round(100 * r.max_mesmo_ponto / r.total, 1),
            "percentil": float(r.rank_pct), "inicio": str(ini.date()), "fim": str(fim.date())}})
(OUT / "roubos_celulares_sp_h3r9.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": feats}, separators=(",", ":")))

df.assign(data=df.data.dt.date)[cols].to_csv(OUT / "ocorrencias_celulares_sp_12m.csv", index=False)

meta = {"fonte": "SSP-SP, Celulares subtraídos (Portal de Estatísticas)", "gerado_em": str(hoje),
        "inicio": str(ini.date()), "fim": str(fim.date()), "boletins": int(len(df)),
        "roubos": int((df.tipo == "roubo").sum()), "furtos": int((df.tipo == "furto").sum()),
        "hexagonos": len(feats), "resolucao_h3": RES}
(OUT / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
log(json.dumps(meta, ensure_ascii=False))
log("top 5 hexágonos:", g.head(5)[["total", "roubos", "furtos", "max_mesmo_ponto"]].to_dict("index"))
(OUT / "diagnostico.txt").write_text("\n".join(diag))
