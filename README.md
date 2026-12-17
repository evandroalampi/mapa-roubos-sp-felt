# Mapa de roubos e furtos de celular em São Paulo para o Felt

Camada atualizada todo mês a partir da base pública **"Celulares subtraídos" da SSP-SP**,
com os últimos 12 meses disponíveis na cidade de São Paulo.

## URLs para o Felt ("Upload from URL", Live, Every month)

- Hexágonos (recomendado): `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/roubos_celulares_sp_h3r9.geojson`
- Pontos (um por boletim, para mapa de calor): `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ocorrencias_celulares_sp_12m.csv`
  (colunas: lat, lon, tipo, data, hora, faixa, bairro, local)

- Ruas coloridas por intensidade: `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ruas_celulares_sp.geojson`

- **Todos os roubos e furtos** (ruas, intensidade total e por tipo): `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ruas_roubos_furtos_sp.geojson`
- Todos os roubos e furtos (pontos): `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ocorrencias_roubos_furtos_sp_12m.csv`

As URLs só funcionam com o repositório **público**.

## Estado inteiro (todas as cidades num arquivo só)

- Ruas, celulares: `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ruas_celulares_estado.geojson`
- Ruas, todos os roubos e furtos: `https://raw.githubusercontent.com/evandroalampi/mapa-roubos-sp-felt/main/data/ruas_roubos_furtos_estado.geojson.gz`
  (compactado porque sem compactação passa de 100 MB, o limite de arquivo do GitHub; o Felt lê `.gz` direto)

Mesmos campos das camadas da capital, mais `municipio` e `regiao`. A região vem do departamento da Polícia Civil
do local do fato (`capital`, `grande_sp` = DEMACRO, e os DEINTER: `vale_paraiba` 1, `campinas` 2, `ribeirao_preto` 3,
`bauru` 4, `sj_rio_preto` 5, `baixada_santista` 6, `sorocaba` 7, `pres_prudente` 8, `piracicaba` 9, `aracatuba` 10);
BOs registrados por departamentos sem região (ex.: DIPOL, que recebe os BOs online) herdam a região do município.
O risco por pedestre só existe na capital e na Grande SP (a Pesquisa OD cobre apenas a Região Metropolitana) e é
relativo à média de cada uma. `percentil` é em relação ao estado todo.

`data/regioes/cobertura_celulares.csv` mostra, por município, quantos boletins de celular têm coordenada, e
`data/regioes/resumo.json` traz pontos e trechos por região. Para gerar também um arquivo por região:
`python scripts/gerar_ruas_regioes.py data --por-regiao`.

## Campos dos hexágonos (H3 resolução 9, ~175 m de lado)

| campo | significado |
|---|---|
| total, roubos, furtos | boletins no período |
| media_mensal | total / 12 |
| pct_roubo, pct_noite | % de roubos e % entre 18h e 6h (pela hora do BO) |
| pct_mesmo_ponto | % dos boletins do hexágono numa mesma coordenada (alto = endereço genérico, ex. estação ou delegacia) |
| percentil | posição do hexágono entre todos (0 a 100) |
| inicio, fim | janela de 12 meses |

## Campos das ruas (trechos de ~100 m)

Ruas do Overture Maps (derivadas do OpenStreetMap). Cada boletim vai para o trecho mais próximo, até 50 m.
Só entram trechos com pelo menos um registro.

| campo | significado |
|---|---|
| nome, tipo_via, comp_m | nome da rua, tipo (Local, Coletora, Arterial, Via expressa, Calçadão) e comprimento |
| casos, roubos | boletins no trecho em 12 meses |
| casos_100m | casos por 100 m de rua (trechos menores que 100 m contam como 100 m) |
| intensidade | 1 Muito baixa (até 1), 2 Baixa (até 2), 3 Média (até 5), 4 Alta (até 12), 5 Muito alta (acima de 12 casos por 100 m) |
| pct_roubo, pct_noite, pct_mesmo_ponto, percentil | como nos hexágonos |
| pedestres_dia | pedestres estimados no trecho por dia (média da zona OD distribuída pelos metros de rua; subestima grandes avenidas) |
| casos_por_milhao_pedestres | casos ÷ passagens de pedestres no ano × 1 milhão |
| risco_indice | risco por pedestre suavizado; 1 = média da cidade, 3 = três vezes a média |
| risco | 1 Muito baixo (até 0,75), 2 Baixo (até 1,5), 3 Médio (até 3), 4 Alto (até 6), 5 Muito alto (acima de 6) |

O risco por pedestre segue a ideia do mapadoroubosp.satsfy.cc: divide os casos pela exposição estimada.
Pedestres por zona = viagens a pé + viagens de metrô, trem e ônibus (a caminhada até a estação ou o ponto)
+ 20% das viagens de carro e táxi, da Pesquisa Origem e Destino 2023 do Metrô (tabelas por zona do pacote `odsp`),
em `ref/od2023_pedestres_zonas.geojson`. Para não exagerar trechos com poucos casos, a taxa é puxada para a média
da cidade (2 casos "emprestados").

## Base total de roubos e furtos

Fonte: planilha geral da SSP (`SPDadosCriminais_AAAA.xlsx`), naturezas ROUBO e FURTO (outros, veículo, carga) na capital,
nos últimos 12 meses completos. O tipo vem do campo de conduta da SSP:

| tipo | o que entra |
|---|---|
| transeunte | roubo/furto a pessoa na rua (conduta Transeunte, Pessoa, Saidinha de banco) |
| veiculo | roubo e furto de veículo |
| interior_veiculo | objetos de dentro do veículo e motoristas de aplicativo |
| estabelecimento | comércio, bancos, escolas, condomínios comerciais |
| transporte_coletivo | dentro de ônibus, trem e metrô |
| carga | roubo e furto de carga |
| outros | conduta "Outros" ou em branco (a maior parte dos furtos) |
| celular | ocorrências cujo BO também está na base de celulares subtraídos (pode somar com os tipos acima) |

Campos extras das ruas: `n_<tipo>` (casos do tipo no trecho) e `int_<tipo>` (0 a 5: 0 sem registro, 1 até 1,
2 até 2, 3 até 4, 4 até 8, 5 acima de 8 casos por 100 m) para transeunte, veiculo, celular, estabelecimento,
interior_veiculo e transporte_coletivo. A `intensidade` total usa faixas de 2, 5, 12 e 30 casos por 100 m.

## Como funciona

O GitHub Actions (`.github/workflows/atualizar.yml`) roda no dia 10 de cada mês: baixa as planilhas do ano
atual e do anterior, filtra roubo e furto na capital, remove linhas repetidas do mesmo boletim
(cada linha da SSP é um objeto), descarta coordenadas inválidas e grava os arquivos em `data/`.
Também pode ser rodado à mão em Actions > Atualizar camada SSP > Run workflow.

Cuidados: são só ocorrências registradas (há subnotificação), e o endereço é digitado no BO.
Fonte: Secretaria da Segurança Pública do Estado de São Paulo. A SSP informa que a base não é estatística oficial.
