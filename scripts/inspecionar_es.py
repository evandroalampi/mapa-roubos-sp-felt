"""Inspeciona as bases de roubo/furto da SESP-ES (dados.es.gov.br): baixa os CSVs inteiros e grava
período, contagem por mês, preenchimento de logradouro/bairro e municípios em ref/es/estatisticas.txt."""
import io, sys
from pathlib import Path
import pandas as pd, requests

OUT = Path("ref/es"); OUT.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0"}
rec = pd.read_csv(OUT / "recursos.csv")
rec = rec[rec.dataset.str.match(r"^(roubo|furto)-") & ~rec.dataset.str.contains("2023")]
log = []
def p(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log.append(s)
todos = []
for _, r in rec.iterrows():
    try:
        b = requests.get(r.url, headers=H, timeout=300).content
        txt = None
        for enc in ("utf-8-sig", "latin-1"):
            try: txt = b.decode(enc); break
            except UnicodeDecodeError: pass
        sep = ";" if txt[:5000].count(";") > txt[:5000].count(",") else ","
        df = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str, on_bad_lines="skip")
        df.columns = [c.strip().upper() for c in df.columns]
        d = pd.to_datetime(df["DATA DO FATO"], dayfirst=True, errors="coerce")
        lg = df["LOGRADOURO"].fillna("").str.strip().str.upper()
        sem = lg.isin(["", "S/I", "NAO INFORMADA", "NÃO INFORMADA", "SEM INFORMACAO", "SEM INFORMAÇÃO", "NAO INFORMADO"]) | (lg.str.len() < 4)
        p(f"\n## {r.dataset}: {len(df)} linhas, {len(b)/1e6:.1f} MB, sep '{sep}'")
        p(f"período: {d.min()} a {d.max()} | sem data: {d.isna().mean():.1%} | logradouro sem informação: {sem.mean():.1%}")
        p("por ano:", d.dt.year.value_counts().sort_index().to_dict())
        p("últimos meses:", d.dt.to_period("M").value_counts().sort_index().tail(8).astype(int).to_dict())
        p("TIPO DE LOCAL:", df.get("TIPO DE LOCAL", pd.Series(dtype=str)).value_counts().head(6).to_dict())
        p("municípios:", df["MUNICÍPIO"].value_counts().head(8).to_dict())
        p("nº ocorrência único:", df["Nº OCORRÊNCIA"].nunique())
        todos.append(df.assign(base=r.dataset, _data=d, _sem=sem))
    except Exception as e:
        p(f"\n## {r.dataset}: erro {e.__class__.__name__}: {e}")
t = pd.concat(todos)
p("\n## total:", len(t), "| ocorrências únicas:", t["Nº OCORRÊNCIA"].nunique())
u = t.drop_duplicates("Nº OCORRÊNCIA")
p("Grande Vitória (5 municípios):", u["MUNICÍPIO"].str.upper().isin(["VITORIA", "VILA VELHA", "SERRA", "CARIACICA", "VIANA"]).sum())
p("amostra de logradouros (Vitória):", u[u["MUNICÍPIO"].str.upper() == "VITORIA"]["LOGRADOURO"].value_counts().head(25).to_dict())
(OUT / "estatisticas.txt").write_text("\n".join(log))
