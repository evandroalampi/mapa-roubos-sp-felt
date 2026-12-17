"""
Base de TODOS os roubos e furtos na cidade de São Paulo (últimos 12 meses), a partir da
planilha geral da SSP-SP ("SPDadosCriminais_AAAA.xlsx"), com o tipo de cada ocorrência.

Saída: data/ocorrencias_roubos_furtos_sp_12m.csv (um ponto por ocorrência)
  colunas: lat, lon, data, hora, faixa, crime (roubo/furto), tipo, celular (1 se o BO também
  está na base de celulares), bairro, local
"""
import io, json, sys, datetime as dt
from pathlib import Path
import pandas as pd
from regioes import coluna_regiao, coluna_municipio, completar_por_municipio, no_estado

RAW = Path("raw")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "data")
log_l = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log_l.append(s)

def ler(f):
    xl = pd.ExcelFile(f, engine="calamine")
    abas = [a for a in xl.sheet_names if not a.upper().startswith(("CAMPOS", "METOD", "DICION"))]
    df = pd.concat([pd.read_excel(xl, sheet_name=a, dtype=str) for a in abas], ignore_index=True)
    df.columns = [str(c).strip().upper() for c in df.columns]
    log(f"{f.name}: abas {abas}, {len(df)} linhas")
    return df

arqs = sorted(RAW.glob("SPDadosCriminais_*.xlsx"))
if not arqs:
    sys.exit("nenhuma planilha SPDadosCriminais em raw/")
df = pd.concat([ler(f) for f in arqs], ignore_index=True)
nat = df.NATUREZA_APURADA.astype(str).str.upper().str.strip()
df = df[nat.str.startswith(("ROUBO", "FURTO"))].copy()
df["_capital"] = df.NOME_MUNICIPIO.astype(str).str.upper().str.strip() == "S.PAULO"
df["municipio"] = coluna_municipio(df, "NOME_MUNICIPIO_CIRCUNSCRICAO", "NOME_MUNICIPIO")
df["regiao"] = coluna_regiao(df, "NOME_DEPARTAMENTO_CIRCUNSCRICAO", "NOME_DEPARTAMENTO")
nat = df.NATUREZA_APURADA.astype(str).str.upper().str.strip()
log("estado, roubos e furtos:", len(df), "| capital:", int(df._capital.sum()), nat[df._capital].value_counts().to_dict())
log("departamentos (circunscrição):", df.get("NOME_DEPARTAMENTO_CIRCUNSCRICAO", pd.Series(dtype=str)).value_counts().head(15).to_dict())
sem = df.regiao == "outros"
log("sem região pelo departamento:", int(sem.sum()), df.loc[sem, "NOME_DEPARTAMENTO"].value_counts().head(8).to_dict())
df["regiao"] = completar_por_municipio(df.regiao, df.municipio)
log("regiões:", df.regiao.value_counts().to_dict())

chave = ["ANO_BO", "NUM_BO", "NOME_DELEGACIA"]
antes = len(df); df = df.drop_duplicates(subset=chave + ["NATUREZA_APURADA"])
log(f"dedupe por BO + natureza: {antes} -> {len(df)}")
nat = df.NATUREZA_APURADA.astype(str).str.upper().str.strip()

df["data"] = pd.to_datetime(df.DATA_OCORRENCIA_BO, errors="coerce")
fim = df.data.max().normalize()
# o mês mais recente pode estar incompleto: usa o último mês com ao menos 70% da média
mens = df[df._capital].groupby(df.data.dt.to_period("M")).size()
ult = mens[mens >= 0.7 * mens.tail(6).median()].index.max()
fim = min(fim, ult.to_timestamp(how="end").normalize())
ini = (fim - pd.DateOffset(months=12)) + pd.Timedelta(days=1)
df = df[(df.data >= ini) & (df.data <= fim)]
log(f"janela: {ini.date()} a {fim.date()} -> {len(df)} ocorrências")

num = lambda s: pd.to_numeric(s.astype(str).str.replace(",", ".", regex=False), errors="coerce")
df["lat"], df["lon"] = num(df.LATITUDE), num(df.LONGITUDE)
ok = df._capital & df.lat.between(-24.1, -23.3) & df.lon.between(-46.9, -46.3)
log(f"capital com coordenada válida: {ok.sum()} de {int(df._capital.sum())} ({100*ok.sum()/max(1, df._capital.sum()):.1f}%)")
fora = (df.regiao != "capital") & (df.municipio != "S.PAULO") & ~ok
ok_estado = no_estado(df.lat, df.lon)
log(f"fora da capital: {int(fora.sum())} ocorrências, {int((fora & ok_estado).sum())} com coordenada no estado")
df["_cap"] = ok
df = df[ok | (fora & ok_estado)].copy()
nat = df.NATUREZA_APURADA.astype(str).str.upper().str.strip()
cond = df.DESCR_CONDUTA.fillna("").astype(str).str.strip().str.upper()

df["crime"] = nat.str.split().str[0].str.lower()          # roubo / furto
tipo = pd.Series("outros", index=df.index)
tipo[cond.isin(["TRANSEUNTE", "PESSOA", "SAIDINHA DE BANCO"])] = "transeunte"
tipo[cond.isin(["ESTABELECIMENTO COMERCIAL", "INTERIOR ESTABELECIMENTO", "ESTABELECIMENTO-OUTROS",
                "CONDOMÍNIO COMERCIAL", "ESTABELECIMENTO ENSINO", "JOALHERIA", "CAIXA ELETRÔNICO",
                "ESTABELECIMENTO BANCÁRIO (ROUBO/FURTO A BANCO)"])] = "estabelecimento"
tipo[cond.isin(["INTERIOR TRANSPORTE COLETIVO", "COLETIVO"])] = "transporte_coletivo"
tipo[cond.isin(["INTERIOR DE VEÍCULO", "APLICATIVO DE MOBILIDADE URBANA"])] = "interior_veiculo"
tipo[nat.str.contains("VEÍCULO")] = "veiculo"
tipo[nat.str.contains("CARGA")] = "carga"
df["tipo"] = tipo
log("tipos:", df.tipo.value_counts().to_dict())
log("condutas em 'outros':", cond[tipo == "outros"].value_counts().head(8).to_dict())

# celulares: BOs que também aparecem na base de celulares subtraídos
cel_f = RAW / "bos_celular.csv"
if cel_f.exists():
    cel = pd.read_csv(cel_f, dtype=str)
    k = df[chave].astype(str).agg("|".join, axis=1)
    kc = set(cel[chave].astype(str).agg("|".join, axis=1))
    df["celular"] = k.isin(kc).astype(int)
    log(f"ocorrências com celular: {df.celular.sum()} ({100*df.celular.mean():.1f}%)")
else:
    df["celular"] = 0; log("sem raw/bos_celular.csv: coluna celular zerada")

hr = df.HORA_OCORRENCIA_BO.fillna("").astype(str).str.strip()
hh = pd.to_numeric(hr.str.extract(r"^(\d{1,2}):")[0], errors="coerce")
df["hora"] = hr.str[:5].where(hh.notna(), "")
faixa = pd.cut(hh, [-1, 5, 11, 17, 23], labels=["Madrugada", "Manhã", "Tarde", "Noite"]).astype(object).where(hh.notna(), None)
per = df.get("DESC_PERIODO", pd.Series("", index=df.index)).fillna("").astype(str).str.upper().str.strip()
mapa_per = {"DE MADRUGADA": "Madrugada", "PELA MANHÃ": "Manhã", "A TARDE": "Tarde", "A NOITE": "Noite"}
df["faixa"] = faixa.where(faixa.notna(), per.map(mapa_per)).fillna("")
df["bairro"] = df.BAIRRO.fillna("").astype(str).str.title()
df["local"] = df.DESCR_TIPOLOCAL.fillna("").astype(str).str.title()
cols = ["lat", "lon", "data", "hora", "faixa", "crime", "tipo", "celular", "bairro", "local"]
OUT.mkdir(exist_ok=True)
df["municipio"] = df.municipio.str.title()
est = df[~df._cap]
est.assign(data=est.data.dt.date)[cols + ["municipio", "regiao"]].to_csv(RAW / "pontos_total_estado.csv", index=False)
log(f"pontos fora da capital gravados: {len(est)}", est.regiao.value_counts().to_dict())
df = df[df._cap].copy()
df.assign(data=df.data.dt.date)[cols].to_csv(OUT / "ocorrencias_roubos_furtos_sp_12m.csv", index=False)
meta = {"fonte": "SSP-SP, SPDadosCriminais (Portal de Estatísticas)", "gerado_em": str(dt.date.today()),
        "inicio": str(ini.date()), "fim": str(fim.date()), "ocorrencias": int(len(df)),
        "roubos": int((df.crime == "roubo").sum()), "furtos": int((df.crime == "furto").sum()),
        "por_tipo": df.tipo.value_counts().to_dict(), "com_celular": int(df.celular.sum())}
(OUT / "metadata_total.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
log(json.dumps(meta, ensure_ascii=False))
