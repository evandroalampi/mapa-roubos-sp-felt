import sys, io, pandas as pd
from pathlib import Path
out=[]
for f in sorted(Path("raw").glob("*.xlsx")):
    xl=pd.ExcelFile(f, engine="calamine"); out.append(f"## {f.name} {f.stat().st_size/1e6:.1f}MB abas={xl.sheet_names}")
    for a in xl.sheet_names:
        if a.upper().startswith(("METOD","DICION")): continue
        df=pd.read_excel(xl, sheet_name=a, dtype=str); df.columns=[str(c).strip().upper() for c in df.columns]
        out.append(f"### {a}: {len(df)} linhas; colunas: {list(df.columns)}")
        for c in ("NATUREZA_APURADA","RUBRICA","DESCR_CONDUTA","NOME_MUNICIPIO","DESCR_TIPOLOCAL","DESCR_PERIODO"):
            if c in df.columns: out.append(f"{c}: {df[c].value_counts().head(25).to_dict()}")
        sp=df[df["NOME_MUNICIPIO"].astype(str).str.upper().str.strip()=="S.PAULO"] if "NOME_MUNICIPIO" in df else df.iloc[:0]
        out.append(f"capital: {len(sp)} linhas")
        for c in ("RUBRICA","DESCR_CONDUTA","DESCR_TIPOLOCAL"):
            if c in sp.columns: out.append(f"capital {c}: {sp[c].value_counts().head(30).to_dict()}")
        if "NATUREZA_APURADA" in sp: out.append(f"capital NATUREZA: {sp.NATUREZA_APURADA.value_counts().head(30).to_dict()}")
        for c in ("LATITUDE","DATA_OCORRENCIA_BO","DATA_OCORRENCIA","HORA_OCORRENCIA","HORA_OCORRENCIA_BO","MES_ESTATISTICA"):
            if c in df.columns: out.append(f"{c} amostra: {df[c].dropna().head(3).tolist()} | nulos {df[c].isna().mean():.2f}")
Path("ref").mkdir(exist_ok=True); Path("ref/diag_ssp.txt").write_text("\n".join(out)); print("\n".join(out)[:3000])
