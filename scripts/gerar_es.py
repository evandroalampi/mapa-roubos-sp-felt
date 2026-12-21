"""
Camadas de ruas do Espírito Santo a partir das bases abertas da SESP-ES (dados.es.gov.br).

As bases da SESP-ES (uma por tipo: roubo a pessoa, furto de celular, roubo em comércio...) trazem
município, bairro e o nome do logradouro digitado no boletim, mas não trazem coordenadas. Por isso
cada ocorrência é geocodificada pelo nome da rua com o CNEFE 2022 do IBGE (todos os endereços do
estado com coordenada, nome da rua e bairro):

  1. rua + bairro encontrados no CNEFE -> um endereço dessa rua dentro do bairro (precisao = "rua_bairro")
  2. rua encontrada, mas não com esse bairro no CNEFE -> um endereço da rua a até 1,5 km do centro do
     bairro (precisao = "rua_perto_bairro"); sem bairro conhecido, um endereço da rua se ela tiver até
     3 km de extensão (precisao = "rua")
  3. sem rua -> centro do bairro (precisao = "bairro"); fica no CSV de pontos, mas não entra nas ruas
O endereço é sorteado de forma fixa (pelo número da ocorrência) entre os endereços da rua no bairro,
então os casos se espalham pelo trecho da rua naquele bairro, sem inventar o número da casa.

Saídas em data/es/:
  ocorrencias_roubos_furtos_es_12m.csv, ruas_roubos_furtos_es.geojson, ruas_celulares_es.geojson,
  geocodificacao.csv (resultado por município), metadata.json
"""
import difflib, hashlib, io, json, re, sys, unicodedata, zipfile, datetime as dt
from pathlib import Path
import numpy as np, pandas as pd, geopandas as gpd, requests
import pyarrow.dataset as ds
from gerar_ruas import ler_overture, ler_segmentos, cortar, camada, gravar

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "data") / "es"
OUT.mkdir(parents=True, exist_ok=True)
RAW = Path("raw/es"); RAW.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0"}
API = "https://dados.es.gov.br/api/3/action"
ORG = "sesp-secretaria-de-estado-da-seguranca-publica-e-defesa-social"
CNEFE = "https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/Arquivos_CNEFE/CSV/UF/32_ES.zip"
RMGV = {"VITORIA", "VILA VELHA", "SERRA", "CARIACICA", "VIANA", "GUARAPARI", "FUNDAO"}
CRS = 31984          # SIRGAS 2000 / UTM 24S
EXT_MAX = 3000       # rua sem bairro só é usada se tiver até 3 km
NA_RUA = ["rua_bairro", "rua_perto_bairro", "rua"]
log_l = []
def log(*a):
    s = " ".join(str(x) for x in a); print(s, flush=True); log_l.append(s)

# ---------------------------------------------------------------- normalização de nomes
TIPOS_VIA = {"AV": "AVENIDA", "AVEN": "AVENIDA", "AVENIDA": "AVENIDA", "R": "RUA", "RUA": "RUA",
             "ROD": "RODOVIA", "RODOVIA": "RODOVIA", "EST": "ESTRADA", "ESTR": "ESTRADA", "ESTRADA": "ESTRADA",
             "TV": "TRAVESSA", "TRAV": "TRAVESSA", "TRAVESSA": "TRAVESSA", "PCA": "PRACA", "PC": "PRACA",
             "PRACA": "PRACA", "AL": "ALAMEDA", "ALAMEDA": "ALAMEDA", "BC": "BECO", "BECO": "BECO",
             "ESC": "ESCADARIA", "ESCADARIA": "ESCADARIA", "LAD": "LADEIRA", "LADEIRA": "LADEIRA",
             "VIA": "VIA", "VIELA": "VIELA", "LARGO": "LARGO", "LGO": "LARGO", "CAMINHO": "CAMINHO"}
TITULOS = {"DR", "DOUTOR", "DRA", "DOUTORA", "PROF", "PROFESSOR", "PROFA", "PROFESSORA", "CEL", "CORONEL",
           "GOV", "GOVERNADOR", "MAL", "MARECHAL", "PRES", "PRESIDENTE", "SEN", "SENADOR", "DEP", "DEPUTADO",
           "GAL", "GEN", "GENERAL", "CAP", "CAPITAO", "TEN", "TENENTE", "SGT", "SARGENTO", "ENG", "ENGENHEIRO",
           "PE", "PADRE", "FREI", "DOM", "N", "NS", "NSA", "NOSSA", "SENHORA",
           "VER", "VEREADOR", "PREF", "PREFEITO", "MIN", "MINISTRO", "DES", "DESEMBARGADOR", "ALM", "ALMIRANTE",
           "BRIG", "BRIGADEIRO", "COMEND", "COMENDADOR", "DQ", "DUQUE", "PRINC", "PRINCESA", "IRMA", "MADRE"}
VAZIAS = {"DE", "DA", "DO", "DAS", "DOS", "E", "D"}
SEM_RUA = {"", "SI", "S I", "NAO INFORMADA", "NAO INFORMADO", "SEM INFORMACAO", "RUA", "AVENIDA", "NAO SEI",
           "OUTRO LOCAL", "IGNORADO", "SN", "S N", "NI", "SEM NOME", "PROJETADA", "RUA PROJETADA"}

def sem_acento(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Z0-9 ]", " ", s)).strip()

def chave_rua(s, com_tipo=True):
    """'AV. MAL. MASCARENHAS DE MORAES' -> 'MASCARENHAS MORAES' (sem tipo, títulos e preposições)."""
    t = sem_acento(s)
    t = re.split(r"\b(N|NO|NUM|NUMERO|KM|PROXIMO|PROX|ESQUINA|ESQ|EM FRENTE|PERTO)\b\s*\d*", t)[0] if com_tipo else t
    p = t.split()
    if com_tipo and p and p[0] in TIPOS_VIA:
        p = p[1:]
    p = [x for x in p if x not in TITULOS and x not in VAZIAS and not x.isdigit()] or [x for x in p if x not in VAZIAS]
    return fonetica(" ".join(p))

def fonetica(t):
    """Grafias variantes: 'VELLOZO' e 'VELOSO', 'MICHELINI' e 'MICHELLINI', 'YOLANDA' e 'IOLANDA'."""
    t = t.replace("PH", "F").replace("TH", "T").replace("Y", "I").replace("W", "V").replace("Z", "S")
    return re.sub(r"([A-Z])\1+", r"\1", t)

def tipo_via(s):
    p = sem_acento(s).split()
    return TIPOS_VIA.get(p[0], "") if p else ""

def chave_bairro(s):
    p = [x for x in sem_acento(s).split() if x not in VAZIAS]
    if len(p) > 1 and p[0] in ("BAIRRO", "B", "BR", "LOT", "LOTEAMENTO", "CONJ", "CONJUNTO", "JD"):
        p = (["JARDIM"] if p[0] == "JD" else []) + p[1:]
    return " ".join(p)

def sorteio(chave, n):
    return int(hashlib.md5(str(chave).encode()).hexdigest()[:8], 16) % n

# ---------------------------------------------------------------- 1. ocorrências da SESP-ES
r = requests.get(f"{API}/package_search", params={"fq": f"organization:{ORG}", "rows": 1000}, headers=H, timeout=60)
pk = r.json()["result"]["results"]
bases = [(d["name"], res["url"]) for d in pk if re.match(r"^(roubo|furto)-", d["name"]) and not re.search(r"20\d\d", d["name"])
         for res in d.get("resources", []) if str(res.get("format", "")).upper() == "CSV"]
log("bases:", [b for b, _ in bases])
partes = []
for nome, url in bases:
    f = RAW / f"{nome}.csv"
    b = None
    for tent in range(4):
        try:
            b = requests.get(url, headers=H, timeout=300).content; break
        except requests.RequestException as e:
            log(f"{nome}: tentativa {tent + 1} falhou ({e.__class__.__name__})")
    if b is None:
        continue
    f.write_bytes(b)
    try:
        txt = b.decode("utf-8-sig")
    except UnicodeDecodeError:          # as bases atuais vêm em Latin-1
        txt = b.decode("latin-1")
    sep = ";" if txt[:5000].count(";") > txt[:5000].count(",") else ","
    df = pd.read_csv(io.StringIO(txt), sep=sep, dtype=str, on_bad_lines="skip")
    # nomes sem acento ("MUNICÍPIO" -> "MUNICIPIO"); "Nº OCORRÊNCIA" vira "N OCORRENCIA"
    df.columns = [re.sub(r"^N\w? OCORRENCIA$", "N OCORRENCIA", sem_acento(c)) for c in df.columns]
    falta = {"N OCORRENCIA", "DATA DO FATO", "MUNICIPIO", "BAIRRO", "LOGRADOURO"} - set(df.columns)
    if falta:                      # bases antigas de 2023, em outro formato
        log(f"{nome}: ignorada, sem as colunas {sorted(falta)}"); continue
    partes.append(df.assign(base=nome))
    log(f"{nome}: {len(df)} linhas")
df = pd.concat(partes, ignore_index=True)
df["data"] = pd.to_datetime(df["DATA DO FATO"], dayfirst=True, errors="coerce")

base = df.base
df["crime"] = np.where(base.str.startswith("roubo"), "roubo", "furto")
df["celular"] = base.str.contains("celular").astype(int)
pri = {"transeunte": 1, "transporte_coletivo": 2, "estabelecimento": 3, "veiculo": 4, "outros": 9}
df["tipo"] = "outros"
df.loc[base.str.contains("a-pessoa"), "tipo"] = "transeunte"
df.loc[base.str.contains("transporte-coletivo"), "tipo"] = "transporte_coletivo"
df.loc[base.str.contains("comercio"), "tipo"] = "estabelecimento"
df.loc[base.str.contains("veiculo"), "tipo"] = "veiculo"
# uma ocorrência aparece em várias bases (ex.: roubo a pessoa e roubo de celular): uma linha por ocorrência
df["_pri"] = df.tipo.map(pri)
df["_roubo"] = (df.crime == "roubo").astype(int)
agg = df.groupby("N OCORRENCIA").agg(celular=("celular", "max"), _roubo=("_roubo", "max"), _pri=("_pri", "min"))
antes = len(df)
df = df.sort_values("_pri").drop_duplicates("N OCORRENCIA").drop(columns=["celular", "_roubo", "_pri"]).join(agg, on="N OCORRENCIA")
df["crime"] = np.where(df._roubo == 1, "roubo", "furto")
inv = {v: k for k, v in pri.items()}
df["tipo"] = df._pri.map(inv)
log(f"ocorrências únicas: {antes} linhas -> {len(df)}")

fim = df.data.max().normalize()
mens = df.groupby(df.data.dt.to_period("M")).size()
ult = mens[mens >= 0.7 * mens.tail(6).median()].index.max()
fim = min(fim, ult.to_timestamp(how="end").normalize())
ini = (fim - pd.DateOffset(months=12)) + pd.Timedelta(days=1)
df = df[(df.data >= ini) & (df.data <= fim)].copy()
log(f"janela: {ini.date()} a {fim.date()} -> {len(df)} ocorrências")

df["mun_k"] = df["MUNICIPIO"].map(sem_acento)
df["bai_k"] = df["BAIRRO"].map(chave_bairro)
df["rua_k"] = df["LOGRADOURO"].map(chave_rua)
df["tipo_k"] = df["LOGRADOURO"].map(tipo_via)
df.loc[df["LOGRADOURO"].map(sem_acento).isin(SEM_RUA) | (df.rua_k.str.len() < 3), "rua_k"] = ""

# ---------------------------------------------------------------- 2. CNEFE (endereços com coordenada)
zf = RAW / "32_ES.zip"
if not zf.exists():
    zf.write_bytes(requests.get(CNEFE, headers=H, timeout=600).content)
cols = ["COD_MUNICIPIO", "DSC_LOCALIDADE", "NOM_TIPO_SEGLOGR", "NOM_SEGLOGR", "LATITUDE", "LONGITUDE"]
with zipfile.ZipFile(zf) as z:
    cn = pd.read_csv(z.open(z.namelist()[0]), sep=";", usecols=cols, dtype=str)
cn["lat"] = pd.to_numeric(cn.LATITUDE, errors="coerce"); cn["lon"] = pd.to_numeric(cn.LONGITUDE, errors="coerce")
cn = cn.dropna(subset=["lat", "lon"])
cn["rua_k"] = cn.NOM_SEGLOGR.map(lambda s: chave_rua(s, com_tipo=False))
cn["tipo_k"] = cn.NOM_TIPO_SEGLOGR.map(lambda s: TIPOS_VIA.get(sem_acento(s), sem_acento(s)))
cn["bai_k"] = cn.DSC_LOCALIDADE.map(chave_bairro)
cn["_p"] = cn.lat.round(4).astype(str) + "," + cn.lon.round(4).astype(str)
cn = cn.drop_duplicates(["COD_MUNICIPIO", "rua_k", "bai_k", "_p"])   # uma linha por ponto da face, não por domicílio
log(f"CNEFE: {len(cn)} pontos de endereço")

# nome do município: limite municipal do Overture onde cai a maioria de uma amostra dos endereços
cen = cn[["COD_MUNICIPIO", "lat", "lon"]].sample(frac=1, random_state=1).groupby("COD_MUNICIPIO").head(300).reset_index(drop=True)
lim = ler_overture("theme=divisions/type=division_area", -41.9, -21.4, -39.6, -17.8,
                   (ds.field("country") == "BR") & (ds.field("subtype") == "locality"), ["names", "region", "geometry"])
lim = lim[lim.region == "BR-ES"] if "region" in lim else lim
lim["mun_k"] = lim.names.map(lambda n: sem_acento(n["primary"]))
pts = gpd.GeoDataFrame(cen, geometry=gpd.points_from_xy(cen.lon, cen.lat), crs=4326)
nomes = (gpd.sjoin(pts, lim[["mun_k", "geometry"]], how="left", predicate="within")
         .groupby("COD_MUNICIPIO").mun_k.agg(lambda s: s.mode().iat[0] if s.notna().any() else None))
nomes = nomes.fillna(pd.Series({"3205309": "VITORIA"}))   # o limite de Vitória inclui a ilha da Trindade e fica fora da caixa
cn["mun_k"] = cn.COD_MUNICIPIO.map(nomes)
log(f"municípios no CNEFE: {cn.COD_MUNICIPIO.nunique()}, com nome: {nomes.notna().sum()}")
faltam = set(df.mun_k) - set(cn.mun_k.dropna())
if faltam:
    log("municípios das ocorrências sem par no CNEFE:", sorted(faltam)[:20])

# ---------------------------------------------------------------- 3. geocodificação
g_rb = cn.groupby(["mun_k", "rua_k", "bai_k"])
g_r = cn.groupby(["mun_k", "rua_k"])
# extensão de cada rua no município (diagonal da caixa, em metros aproximados)
ext = g_r.agg(la0=("lat", "min"), la1=("lat", "max"), lo0=("lon", "min"), lo1=("lon", "max"))
ext = np.hypot((ext.la1 - ext.la0) * 111e3, (ext.lo1 - ext.lo0) * 104e3)
bai_c = cn.groupby(["mun_k", "bai_k"])[["lat", "lon"]].median()
idx_rb = g_rb.indices; idx_r = g_r.indices
ruas_mun = cn.groupby("mun_k").rua_k.agg(lambda s: sorted(set(s)))
LAT, LON = cn.lat.to_numpy(), cn.lon.to_numpy()
TIPO = cn.tipo_k.to_numpy()

def do_tipo(ix, tipo):
    """Se o BO diz 'Av.' e no CNEFE há uma avenida e uma rua com o mesmo nome, fica com a avenida."""
    if tipo and ix is not None:
        f = ix[TIPO[ix] == tipo]
        if len(f):
            return f
    return ix

def casar_rua(mun, rua):
    """Nome exato; senão, nome do CNEFE que contém o do BO (ou o contrário) se for único."""
    if (mun, rua) in idx_r:
        return rua
    todas = ruas_mun.get(mun, ())
    cands = [c for c in todas if c and (f" {rua} " in f" {c} " or f" {c} " in f" {rua} ") and min(len(c), len(rua)) >= 5]
    if len(cands) == 1:
        return cands[0]
    if len(rua) >= 6:                       # erro de digitação: "DANTE MICHELINE" -> "DANTE MICHELINI"
        perto = difflib.get_close_matches(rua, list(todas), n=2, cutoff=0.88)
        if len(perto) == 1 or (len(perto) == 2 and difflib.SequenceMatcher(None, rua, perto[0]).ratio() > difflib.SequenceMatcher(None, rua, perto[1]).ratio() + 0.04):
            return perto[0]
    return None

lat, lon, prec = [], [], []
memo = {}
for occ, mun, bai, rua, tip in zip(df["N OCORRENCIA"], df.mun_k, df.bai_k, df.rua_k, df.tipo_k):
    k = (mun, bai, rua, tip)
    if k not in memo:
        rr = casar_rua(mun, rua) if rua else None
        if rr and (mun, rr, bai) in idx_rb:
            memo[k] = ("rua_bairro", do_tipo(idx_rb[(mun, rr, bai)], tip))
        elif rr and (mun, bai) in bai_c.index:
            c = bai_c.loc[(mun, bai)]; ix = do_tipo(idx_r[(mun, rr)], tip)
            d = np.hypot((LAT[ix] - c.lat) * 111e3, (LON[ix] - c.lon) * 104e3)
            perto = ix[d <= 1500]
            if len(perto):
                memo[k] = ("rua_perto_bairro", perto)
            elif ext.get((mun, rr), 1e9) <= EXT_MAX:
                memo[k] = ("rua", ix)
            else:
                memo[k] = ("bairro", None)
        elif rr and ext.get((mun, rr), 1e9) <= EXT_MAX:
            memo[k] = ("rua", do_tipo(idx_r[(mun, rr)], tip))
        elif (mun, bai) in bai_c.index:
            memo[k] = ("bairro", None)
        else:
            memo[k] = ("municipio", None)
    p, ix = memo[k]
    if ix is not None:
        i = ix[sorteio(occ, len(ix))]
        lat.append(LAT[i]); lon.append(LON[i])
    elif p == "bairro":
        c = bai_c.loc[(mun, bai)]; lat.append(c.lat); lon.append(c.lon)
    else:
        lat.append(np.nan); lon.append(np.nan)
    prec.append(p)
df["lat"], df["lon"], df["precisao"] = lat, lon, prec
log("precisão:", df.precisao.value_counts().to_dict())
geo = (df.assign(ok=df.precisao.isin(NA_RUA)).groupby("MUNICIPIO")
       .agg(ocorrencias=("ok", "size"), na_rua=("ok", "sum")).sort_values("ocorrencias", ascending=False))
geo["pct_na_rua"] = (100 * geo.na_rua / geo.ocorrencias).round(1)
geo.to_csv(OUT / "geocodificacao.csv")
log("por município:", geo.head(12).to_dict("index"))
nao = df[(df.precisao.isin(["bairro", "municipio"])) & (df.rua_k != "")]
log("ruas não encontradas mais frequentes:", (nao["MUNICIPIO"] + " | " + nao["LOGRADOURO"]).value_counts().head(30).to_dict())

# ---------------------------------------------------------------- 4. pontos e ruas
hr = df["HORA DO FATO"].fillna("").astype(str).str.strip()
hh = pd.to_numeric(hr.str.extract(r"^(\d{1,2}):")[0], errors="coerce")
df["hora"] = hr.str[:5].where(hh.notna(), "")
df["faixa"] = pd.cut(hh, [-1, 5, 11, 17, 23], labels=["Madrugada", "Manhã", "Tarde", "Noite"]).astype(object).where(hh.notna(), "")
df["bairro"] = df["BAIRRO"].fillna("").str.title()
df["local"] = df["TIPO DE LOCAL"].fillna("").str.title()
df["municipio"] = df["MUNICIPIO"].fillna("").str.title()
df["regiao"] = np.where(df.mun_k.isin(RMGV), "grande_vitoria", "interior_es")
cols = ["lat", "lon", "data", "hora", "faixa", "crime", "tipo", "celular", "bairro", "local", "municipio", "regiao", "precisao"]
df.assign(data=df.data.dt.date)[cols].to_csv(OUT / "ocorrencias_roubos_furtos_es_12m.csv", index=False)

meta = {"fonte": "SESP-ES, bases de roubo e furto (dados.es.gov.br), geocodificadas pelo nome da rua com o CNEFE 2022",
        "gerado_em": str(dt.date.today()), "inicio": str(ini.date()), "fim": str(fim.date()),
        "ocorrencias": int(len(df)), "na_rua": int(df.precisao.isin(NA_RUA).sum()),
        "precisao": df.precisao.value_counts().to_dict(), "por_tipo": df.tipo.value_counts().to_dict(),
        "com_celular": int(df.celular.sum())}
(OUT / "metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2))
log(json.dumps(meta, ensure_ascii=False))

rua = df[df.precisao.isin(NA_RUA)].copy()
la0, la1 = rua.lat.min() - 0.01, rua.lat.max() + 0.01; lo0, lo1 = rua.lon.min() - 0.01, rua.lon.max() + 0.01
seg = ler_segmentos(lo0, la0, lo1, la1, CRS)
gp = gpd.GeoSeries(gpd.points_from_xy(rua.lon, rua.lat), crs=4326).to_crs(CRS)
perto = sorted(set(seg.sindex.query(gp.values, predicate="dwithin", distance=300)[1]))
tr = cortar(seg.iloc[perto]); del seg
log("trechos de rua:", len(tr))
tot = camada(tr, rua.drop(columns=["precisao"]), meta, zonas=False)
gravar(tot, OUT / "ruas_roubos_furtos_es.geojson")
cel = rua[rua.celular == 1].drop(columns=["tipo", "celular", "precisao"]).rename(columns={"crime": "tipo"})
camada_cel = camada(tr, cel, meta, zonas=False)
gravar(camada_cel, OUT / "ruas_celulares_es.geojson")
(OUT / "ultima_execucao.log").write_text("\n".join(log_l))
