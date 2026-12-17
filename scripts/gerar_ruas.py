"""
Camada de ruas por intensidade de roubos e furtos (cidade de São Paulo e, via
gerar_ruas_regioes.py, as demais regiões do estado).

Entrada: data/ocorrencias_celulares_sp_12m.csv (gerado por gerar_camada.py) ou
data/ocorrencias_roubos_furtos_sp_12m.csv (gerar_total.py).
Ruas: Overture Maps (segmentos viários derivados do OpenStreetMap), baixados do S3 público.
Cada boletim vai para o trecho de rua mais próximo, até 50 m. Trechos longos são
cortados em pedaços de ~100 m. A intensidade é casos por 100 m de rua em 12 meses.

Saída: data/ruas_celulares_sp.geojson (ou o caminho passado)
"""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd, geopandas as gpd, shapely
from shapely.ops import substring
import pyarrow.dataset as ds, pyarrow.fs as pfs

OVERTURE = "2026-11-18.0"
RAIO = 50          # metros entre o boletim e a rua
PEDACO = 100       # tamanho alvo dos trechos (m)
CRS_M = 31983      # SIRGAS 2000 / UTM 23S
CLASSES = ["motorway", "trunk", "primary", "secondary", "tertiary", "residential",
           "living_street", "unclassified", "pedestrian"]
NOMES_CLASSE = {"motorway": "Via expressa", "trunk": "Via expressa", "primary": "Arterial",
                "secondary": "Arterial", "tertiary": "Coletora", "residential": "Local",
                "living_street": "Local", "unclassified": "Local", "pedestrian": "Calçadão"}
ZONAS_OD = Path(__file__).resolve().parent.parent / "ref" / "od2023_pedestres_zonas.geojson"
TIPOS_TODOS = ["transeunte", "veiculo", "interior_veiculo", "estabelecimento",
               "transporte_coletivo", "carga", "outros"]

_fs = None
def ler_overture(caminho, xmin, ymin, xmax, ymax, filtro_extra, cols):
    global _fs
    _fs = _fs or pfs.S3FileSystem(anonymous=True, region="us-west-2")
    b = lambda f: ds.field("bbox", f)
    caixa = (b("xmin") > xmin) & (b("xmax") < xmax) & (b("ymin") > ymin) & (b("ymax") < ymax)
    t = ds.dataset(f"overturemaps-us-west-2/release/{OVERTURE}/{caminho}", filesystem=_fs,
                   format="parquet").to_table(columns=cols, filter=caixa & filtro_extra).to_pandas()
    return gpd.GeoDataFrame(t.drop(columns="geometry"), geometry=shapely.from_wkb(t.geometry), crs=4326)


def ler_segmentos(xmin, ymin, xmax, ymax, crs=CRS_M):
    seg = ler_overture("theme=transportation/type=segment", xmin, ymin, xmax, ymax,
                       (ds.field("subtype") == "road") & ds.field("class").isin(CLASSES),
                       ["id", "names", "class", "geometry"])
    seg["nome"] = seg.names.map(lambda n: (n or {}).get("primary") or "")
    return seg.drop(columns="names").to_crs(crs)


def cortar(seg):
    """Corta os segmentos em pedaços de ~100 m."""
    linhas, idx = [], []
    for i, g in zip(seg.index, seg.geometry):
        L = g.length
        n = max(1, int(round(L / PEDACO)))
        if n == 1:
            linhas.append(g); idx.append(i); continue
        for k in range(n):
            linhas.append(substring(g, L * k / n, L * (k + 1) / n)); idx.append(i)
    tr = gpd.GeoDataFrame(seg.loc[idx, ["nome", "class"]].reset_index(drop=True), geometry=linhas, crs=seg.crs)
    tr["comp_m"] = tr.length.round(0)
    return tr


def camada(tr, p, meta=None, zonas=True):
    """Associa os pontos (DataFrame com lat/lon) aos trechos e calcula intensidade e risco.
    Devolve um GeoDataFrame em EPSG:4326 só com os trechos com registro."""
    tr = tr.copy()
    crs = tr.crs
    meta = meta or {}
    if "crime" not in p.columns:            # base de celulares: a coluna "tipo" é roubo/furto
        p = p.rename(columns={"tipo": "crime"})
    TIPOS = [t for t in TIPOS_TODOS if "tipo" in p and (p.tipo == t).any()]
    p = gpd.GeoDataFrame(p, geometry=gpd.points_from_xy(p.lon, p.lat), crs=4326).to_crs(crs)
    j = gpd.sjoin_nearest(p, tr[["geometry"]], how="inner", max_distance=RAIO, distance_col="dist")
    j = j[~j.index.duplicated()]            # empate: um boletim conta uma vez
    print(f"boletins associados a uma rua: {len(j)} de {len(p)} ({100*len(j)/max(1, len(p)):.1f}%)")

    j["_pt"] = j.lat.round(5).astype(str) + "," + j.lon.round(5).astype(str)
    for t in TIPOS:
        j[f"n_{t}"] = (j.tipo == t).astype(int)
    extra = {f"n_{t}": (f"n_{t}", "sum") for t in TIPOS}
    if "celular" in j:
        extra["n_celular"] = ("celular", "sum")
    g = j.groupby("index_right").agg(casos=("crime", "size"),
                                      roubos=("crime", lambda s: int((s == "roubo").sum())),
                                      **extra,
                                      noite=("faixa", lambda s: int(s.isin(["Noite", "Madrugada"]).sum())))
    g["max_ponto"] = j.groupby(["index_right", "_pt"]).size().groupby(level=0).max()
    if "municipio" in j:                    # município mais frequente entre os boletins do trecho
        g["municipio"] = j.groupby("index_right").municipio.agg(lambda s: s.mode().iat[0] if len(s.mode()) else "")
    tr = tr.join(g)
    cnt = ["casos", "roubos", "noite", "max_ponto"] + list(extra)
    tr[cnt] = tr[cnt].fillna(0).astype(int)
    # ---- exposição de pedestres (Pesquisa OD 2023, por zona; cobre só a Região Metropolitana) ----
    # pedestres/dia da zona = viagens a pé + viagens de metrô, trem e ônibus (a pé até a estação/ponto)
    # + parte das de carro e fretado; distribuídos igualmente pelos metros de rua da zona.
    if zonas and ZONAS_OD.exists():
        zon = gpd.read_file(ZONAS_OD).to_crs(crs)[["code_zone", "pedestres_dia", "geometry"]]
        cen = tr[["geometry"]].copy(); cen["geometry"] = tr.geometry.interpolate(0.5, normalized=True)
        tr["zona_od"] = gpd.sjoin(cen, zon, how="left", predicate="within")["code_zone"].groupby(level=0).first()
        cobertura = tr.loc[tr.casos > 0, "zona_od"].notna().mean() if (tr.casos > 0).any() else 0
        print(f"trechos com registro dentro de zonas OD: {100*cobertura:.1f}%")
        if cobertura >= 0.5:
            comp_zona = tr.groupby("zona_od").comp_m.sum()
            zon = zon.set_index("code_zone")
            ped_m = (zon.pedestres_dia / comp_zona).rename("ped_m")      # pedestres por metro de rua por dia
            tr = tr.join(ped_m, on="zona_od")
            tr["ped_m"] = tr.ped_m.fillna(tr.ped_m.median())
            tr["pedestres_dia"] = (tr.ped_m * tr.comp_m.clip(lower=PEDACO)).round(0)
            expo = tr.pedestres_dia * 365                                # passagens de pedestres por ano
            taxa_cidade = tr.casos.fillna(0).sum() / expo.sum()
            A = 2.0                                                      # suavização (casos "emprestados" da média)
            tr["risco_indice"] = (((tr.casos.fillna(0) + A) / (expo + A / taxa_cidade)) / taxa_cidade).round(2)
            tr["casos_por_milhao_pedestres"] = (1e6 * tr.casos.fillna(0) / expo).round(1)
            print(f"taxa média: {1e6*taxa_cidade:.2f} casos por milhão de passagens de pedestres")
        tr = tr.drop(columns=["zona_od"])
    tr = tr[tr.casos > 0].copy()            # a camada traz só trechos com registro (o resto fica no mapa base)
    if "risco_indice" in tr:
        tr["risco"] = pd.cut(tr.risco_indice, [0, 0.75, 1.5, 3, 6, float("inf")],
                             labels=["1 Muito baixo", "2 Baixo", "3 Médio", "4 Alto", "5 Muito alto"]).astype(str)
        tr = tr.drop(columns=["ped_m"])
    tr["casos_100m"] = (tr.casos / tr.comp_m.clip(lower=PEDACO) * 100).round(2)
    tr["pct_roubo"] = (100 * tr.roubos / tr.casos).round(0)
    tr["pct_noite"] = (100 * tr.noite / tr.casos).round(0)
    tr["pct_mesmo_ponto"] = (100 * tr.max_ponto / tr.casos).round(0)
    tr["percentil"] = (tr.casos_100m.rank(pct=True) * 100).round(1)
    # faixas fixas (casos por 100 m em 12 meses), estáveis de um mês para outro
    LIM = [0, 1, 2, 5, 12, float("inf")] if not TIPOS else [0, 2, 5, 12, 30, float("inf")]
    tr["intensidade"] = pd.cut(tr.casos_100m, LIM,
                               labels=["1 Muito baixa", "2 Baixa", "3 Média", "4 Alta", "5 Muito alta"]).astype(str)
    # intensidade por tipo (número de 0 a 5): casos do tipo por 100 m em 12 meses
    # 0 = sem registro, 1 = até 1, 2 = até 2, 3 = até 4, 4 = até 8, 5 = acima de 8
    for c in extra:
        t = c[2:]
        if t not in ("transeunte", "veiculo", "celular", "estabelecimento", "interior_veiculo", "transporte_coletivo"):
            continue
        d = tr[c] / tr.comp_m.clip(lower=PEDACO) * 100
        tr[f"int_{t}"] = pd.cut(d, [-1, 0, 1, 2, 4, 8, float("inf")], labels=[0, 1, 2, 3, 4, 5]).astype(int)
        print(f"int_{t}:", tr[f"int_{t}"].value_counts().sort_index().to_dict())
    tr["tipo_via"] = tr["class"].map(NOMES_CLASSE)
    tr = tr.drop(columns=["class", "noite", "max_ponto"]).to_crs(4326)
    tr["geometry"] = shapely.set_precision(tr.geometry, 0.00001)
    if not TIPOS:
        tr["inicio"], tr["fim"] = meta.get("inicio", ""), meta.get("fim", "")
    else:
        tr = tr.drop(columns=["percentil", "casos_por_milhao_pedestres"], errors="ignore")
    tr = tr.sort_values("casos_100m")
    print("trechos com registro:", len(tr), tr.intensidade.value_counts().sort_index().to_dict())
    if "risco" in tr:
        print(tr.risco.value_counts().sort_index().to_dict())
        print(tr.sort_values("risco_indice", ascending=False).head(8)[["nome", "casos", "pedestres_dia", "risco_indice"]].to_string())
    print(tr.sort_values("casos_100m", ascending=False).head(8)[["nome", "casos", "comp_m", "casos_100m", "pct_mesmo_ponto"]].to_string())
    return tr


def gravar(tr, saida):
    saida = Path(saida); saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(tr.to_json(drop_id=True, ensure_ascii=False))
    print("arquivo:", saida, round(saida.stat().st_size / 1e6, 1), "MB")


if __name__ == "__main__":
    pontos_csv = Path(sys.argv[1] if len(sys.argv) > 1 else "data/ocorrencias_celulares_sp_12m.csv")
    saida = Path(sys.argv[2] if len(sys.argv) > 2 else "data/ruas_celulares_sp.geojson")
    BBOX = (-46.83, -24.01, -46.36, -23.35)   # cidade de São Paulo

    lim = ler_overture("theme=divisions/type=division_area", *BBOX,
                       (ds.field("country") == "BR") & (ds.field("subtype") == "locality"), ["names", "geometry"])
    lim = lim[lim.names.map(lambda n: n["primary"]) == "São Paulo"].to_crs(CRS_M)
    cidade = lim.geometry.union_all()
    print("limite da cidade:", round(cidade.area / 1e6), "km²")

    seg = ler_segmentos(*BBOX)
    seg = seg[seg.intersects(cidade)]
    print("segmentos na cidade:", len(seg))
    tr = cortar(seg)
    print("trechos:", len(tr))

    p = pd.read_csv(pontos_csv)
    mf = pontos_csv.with_name("metadata_total.json" if "crime" in p.columns else "metadata.json")
    meta = json.loads(mf.read_text()) if mf.exists() else {}
    gravar(camada(tr, p, meta), saida)
