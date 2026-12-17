"""
Regiões do estado de São Paulo usadas para dividir as camadas fora da capital.

A região vem do departamento da Polícia Civil responsável pelo local do fato
(circunscrição): DECAP = capital, DEMACRO = Grande São Paulo, DEINTER 1 a 10 = interior e litoral.
"""
import re
import pandas as pd

DEINTER = {
    1: ("vale_paraiba", "Vale do Paraíba e Litoral Norte (DEINTER 1, S. J. dos Campos)"),
    2: ("campinas", "Campinas (DEINTER 2)"),
    3: ("ribeirao_preto", "Ribeirão Preto (DEINTER 3)"),
    4: ("bauru", "Bauru (DEINTER 4)"),
    5: ("sj_rio_preto", "São José do Rio Preto (DEINTER 5)"),
    6: ("baixada_santista", "Baixada Santista e Vale do Ribeira (DEINTER 6, Santos)"),
    7: ("sorocaba", "Sorocaba (DEINTER 7)"),
    8: ("pres_prudente", "Presidente Prudente (DEINTER 8)"),
    9: ("piracicaba", "Piracicaba (DEINTER 9)"),
    10: ("aracatuba", "Araçatuba (DEINTER 10)"),
}
NOMES = {"capital": "Capital (DECAP)", "grande_sp": "Grande São Paulo sem a capital (DEMACRO)",
         "outros": "Sem região identificada", **{s: n for s, n in DEINTER.values()}}

# limites do estado (com folga), para descartar coordenadas fora de SP
LAT = (-25.4, -19.7)
LON = (-53.2, -44.1)


def regiao(departamento: str) -> str:
    d = str(departamento or "").upper()
    if "DECAP" in d:
        return "capital"
    if "DEMACRO" in d:
        return "grande_sp"
    m = re.search(r"DEINTER\D{0,4}(\d{1,2})", d)
    if m and int(m.group(1)) in DEINTER:
        return DEINTER[int(m.group(1))][0]
    return "outros"


def coluna_regiao(df: pd.DataFrame, *colunas) -> pd.Series:
    """Região pelo departamento da circunscrição; se vazio, pelo departamento de registro."""
    dep = pd.Series("", index=df.index)
    for c in reversed([c for c in colunas if c in df.columns]):
        v = df[c].fillna("").astype(str).str.strip()
        dep = v.where(v != "", dep)
    return dep.map(regiao)


def coluna_municipio(df: pd.DataFrame, *colunas) -> pd.Series:
    mun = pd.Series("", index=df.index)
    for c in reversed([c for c in colunas if c in df.columns]):
        v = df[c].fillna("").astype(str).str.strip()
        mun = v.where(v != "", mun)
    return mun.str.upper()


def no_estado(lat: pd.Series, lon: pd.Series) -> pd.Series:
    return lat.between(*LAT) & lon.between(*LON) & (lat != 0) & (lon != 0)


def completar_por_municipio(reg: pd.Series, mun: pd.Series) -> pd.Series:
    """Linhas sem região reconhecida herdam a região mais comum do seu município."""
    conhecidas = reg != "outros"
    mapa = (pd.DataFrame({"mun": mun[conhecidas], "reg": reg[conhecidas]})
            .groupby("mun").reg.agg(lambda s: s.mode().iat[0]))
    return reg.where(conhecidas, mun.map(mapa)).fillna("outros")
