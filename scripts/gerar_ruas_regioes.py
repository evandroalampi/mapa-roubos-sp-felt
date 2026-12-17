"""
Camadas de ruas para o estado de São Paulo fora da capital, uma por região
(Grande SP e os 10 DEINTER do interior e litoral).

Entradas (gravadas por gerar_camada.py e gerar_total.py):
  raw/pontos_celulares_estado.csv  boletins de celular com coordenada, fora da capital
  raw/pontos_total_estado.csv      roubos e furtos com coordenada, fora da capital
Saídas, em data/regioes/:
  ruas_celulares_<regiao>.geojson, ruas_roubos_furtos_<regiao>.geojson, resumo.json
"""
import gc, json, sys, time
from pathlib import Path
import pandas as pd, geopandas as gpd
from gerar_ruas import ler_segmentos, cortar, camada, gravar
from regioes import NOMES

RAW = Path("raw")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "data") / "regioes"
VIZINHANCA = 300   # só cortamos as ruas a até 300 m de algum boletim (economiza memória no interior)
MIN_PONTOS = 200   # região com menos pontos que isso é ignorada

bases = {}
for nome, f in (("celulares", RAW / "pontos_celulares_estado.csv"), ("roubos_furtos", RAW / "pontos_total_estado.csv")):
    if f.exists():
        bases[nome] = pd.read_csv(f, low_memory=False)
        print(f"{f.name}: {len(bases[nome])} pontos", bases[nome].regiao.value_counts().to_dict(), flush=True)
if not bases:
    sys.exit("nenhuma base de pontos do estado em raw/")
metas = {"celulares": Path("data/metadata.json"), "roubos_furtos": Path("data/metadata_total.json")}
metas = {k: (json.loads(f.read_text()) if f.exists() else {}) for k, f in metas.items()}
filtro = (sys.argv[2].split(",") if len(sys.argv) > 2 else None)   # opcional: só algumas regiões

regs = sorted(set().union(*[set(b.regiao.unique()) for b in bases.values()]) - {"capital", "outros"})
resumo = {}
for reg in regs:
    if filtro and reg not in filtro:
        continue
    t0 = time.time()
    pts = {k: b[b.regiao == reg] for k, b in bases.items()}
    todos = pd.concat([p[["lat", "lon"]] for p in pts.values()])
    if len(todos) < MIN_PONTOS:
        print(f"\n== {reg}: só {len(todos)} pontos, ignorada"); continue
    # caixa da região sem os pontos extremos (coordenadas trocadas ou de outra cidade)
    lat0, lat1 = todos.lat.quantile([0.002, 0.998]); lon0, lon1 = todos.lon.quantile([0.002, 0.998])
    lat0, lat1, lon0, lon1 = lat0 - 0.02, lat1 + 0.02, lon0 - 0.02, lon1 + 0.02
    crs = 31982 if todos.lon.median() < -48 else 31983          # UTM 22S ou 23S
    print(f"\n== {NOMES.get(reg, reg)}: {len(todos)} pontos | caixa {lon0:.2f},{lat0:.2f},{lon1:.2f},{lat1:.2f}", flush=True)
    pts = {k: p[p.lat.between(lat0, lat1) & p.lon.between(lon0, lon1)] for k, p in pts.items()}

    seg = ler_segmentos(lon0, lat0, lon1, lat1, crs)
    g = gpd.GeoSeries(gpd.points_from_xy(todos.lon, todos.lat), crs=4326).to_crs(crs)
    g = g[g.x.notna()]
    perto = seg.sindex.query(g.values, predicate="dwithin", distance=VIZINHANCA)[1]
    print(f"segmentos na caixa: {len(seg)} | a até {VIZINHANCA} m de um boletim: {len(set(perto))}", flush=True)
    seg = seg.iloc[sorted(set(perto))]
    tr = cortar(seg); del seg; gc.collect()
    print("trechos:", len(tr), flush=True)

    resumo[reg] = {"nome": NOMES.get(reg, reg)}
    for k, p in pts.items():
        if len(p) < MIN_PONTOS:
            continue
        print(f"-- {k}: {len(p)} pontos", flush=True)
        camada_k = camada(tr, p, metas.get(k), zonas=(reg == "grande_sp"))
        saida = OUT / f"ruas_{k}_{reg}.geojson"
        gravar(camada_k, saida)
        resumo[reg][k] = {"pontos": int(len(p)), "trechos": int(len(camada_k)),
                          "arquivo": saida.name, "mb": round(saida.stat().st_size / 1e6, 1),
                          "municipios": int(p.municipio.nunique())}
        del camada_k; gc.collect()
    del tr; gc.collect()
    print(f"{reg}: {time.time() - t0:.0f} s", flush=True)

OUT.mkdir(parents=True, exist_ok=True)
for k in ("celulares", "roubos_furtos"):
    if metas.get(k):
        resumo.setdefault("_periodo", {})[k] = {"inicio": metas[k].get("inicio"), "fim": metas[k].get("fim")}
(OUT / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2))
print(json.dumps(resumo, ensure_ascii=False, indent=1))
