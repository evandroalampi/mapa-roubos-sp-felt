"""Inspeciona os conjuntos de dados da SESP-ES no portal dados.es.gov.br (CKAN):
lista os datasets, baixa uma amostra de cada CSV e grava colunas e primeiras linhas em ref/es/."""
import io, json, sys
from pathlib import Path
import pandas as pd, requests

API = "https://dados.es.gov.br/api/3/action"
OUT = Path("ref/es"); OUT.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0"}
log = []
def p(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log.append(s)

r = requests.get(f"{API}/package_search", params={"fq": "organization:sesp-secretaria-de-estado-da-seguranca-publica-e-defesa-social", "rows": 1000}, headers=H, timeout=60)
p("package_search:", r.status_code)
pk = r.json()["result"]["results"]
p("datasets:", len(pk))
lista = []
for d in pk:
    for res in d.get("resources", []):
        lista.append({"dataset": d["name"], "titulo": d["title"], "recurso": res.get("name"), "formato": res.get("format"),
                      "url": res.get("url"), "modificado": res.get("last_modified") or res.get("metadata_modified"),
                      "tamanho": res.get("size")})
pd.DataFrame(lista).to_csv(OUT / "recursos.csv", index=False)
for d in pk:
    p(f"- {d['name']}: {d['title']} ({len(d.get('resources', []))} recursos) tags={[t['name'] for t in d.get('tags', [])]}")

# amostra: um CSV por dataset (o mais recente), primeiros 2 MB
for d in pk:
    rs = [x for x in d.get("resources", []) if str(x.get("format", "")).upper() in ("CSV", "XLSX", "XLS")]
    if not rs:
        continue
    rs.sort(key=lambda x: (x.get("name") or ""), reverse=True)
    res = rs[0]
    try:
        with requests.get(res["url"], headers=H, timeout=120, stream=True) as rr:
            raw = b""
            for ch in rr.iter_content(1 << 16):
                raw += ch
                if len(raw) > 2_000_000: break
        if str(res.get("format")).upper() == "CSV":
            txt = None
            for enc in ("utf-8-sig", "latin-1"):
                try: txt = raw.decode(enc); break
                except UnicodeDecodeError: pass
            txt = txt.rsplit("\n", 1)[0]
            sep = ";" if txt.count(";") > txt.count(",") else ","
            df = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str, on_bad_lines="skip")
        else:
            df = pd.read_excel(io.BytesIO(raw), dtype=str, nrows=200) if len(raw) < 2_000_000 else pd.DataFrame()
        p(f"\n## {d['name']} / {res.get('name')} ({len(raw)/1e6:.1f} MB lidos)\ncolunas: {list(df.columns)}")
        p(df.head(5).to_string()[:3000])
        for c in df.columns:
            if any(k in c.upper() for k in ("LAT", "LON", "LOGRAD", "BAIRRO", "MUNIC", "RUA", "ENDERE", "TIPO", "NATUREZA", "INCIDENTE")):
                p(f"  {c}: preenchido {df[c].notna().mean():.0%}; exemplos {df[c].dropna().unique()[:6].tolist()}")
    except Exception as e:
        p(f"\n## {d['name']}: erro {e.__class__.__name__}: {e}")
(OUT / "inspecao.txt").write_text("\n".join(log))
