import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas

# 1. Pastas e configurações básicas
pasta_scripts = Path(__file__).parent
pasta_base = pasta_scripts.parent
PASTA_DADOS = pasta_base / "data"

ARQUIVO_CSV = PASTA_DADOS / "openfoodfacts_brazil.csv"
ARQUIVO_METADADOS = PASTA_DADOS / "dataset_metadata.json"

URL_API = "https://world.openfoodfacts.org/api/v2/search"
CABECALHOS = {"User-Agent": "NutriGuardAI/1.0 (Projeto Integrador Sprint 08)"}

NOTAS = ["a", "b", "c", "d", "e"]
TAMANHO_PAGINA = 100
PAGINAS_POR_NOTA = 5  # 5 páginas x 100 = até 500 produtos por nota (~2.500 no total)
PAUSA_SEGUNDOS = 6.5  # limite oficial da API: 10 requisições por minuto
TEMPO_LIMITE_SEGUNDOS = 30

# Esses nomes ficam em inglês porque são os campos exigidos pela API da Open Food Facts
CAMPOS_API = (
    "code,product_name,brands,categories_tags,"
    "nutriscore_grade,nova_group,additives_n,nutriments"
)


# 2. Busca 1 página na API (com até 3 tentativas se der erro)
def buscar_pagina(nota, pagina, tamanho_pagina=TAMANHO_PAGINA):
    # As chaves abaixo ficam em inglês porque são os nomes que a API espera
    parametros = {
        "countries_tags_en": "brazil",
        "nutrition_grades_tags": nota,
        "page": pagina,
        "page_size": tamanho_pagina,
        "fields": CAMPOS_API,
    }

    for tentativa in range(1, 4):
        try:
            resposta = httpx.get(
                URL_API,
                headers=CABECALHOS,
                params=parametros,
                timeout=TEMPO_LIMITE_SEGUNDOS,
            )

            if resposta.status_code == 200:
                return resposta.json()

            print(f"  Erro {resposta.status_code}. Tentando de novo...")
        except Exception as erro:
            print(f"  Erro de conexão: {erro}. Tentando de novo...")

        if tentativa < 3:
            time.sleep(10)

    print(f"  Não consegui buscar nota {nota}, página {pagina}.")
    return None


# 3. Converte texto/número para decimal (ou devolve None se vier vazio)
def converter_numero(valor):
    if valor is None or valor == "":
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


# 4. Pega só os campos que vamos usar de cada produto retornado pela API
def extrair_produto(produto):
    codigo = produto.get("code")
    nota = produto.get("nutriscore_grade")

    if not codigo or not nota:
        return None

    nota = str(nota).strip().lower()
    if nota not in NOTAS:
        return None

    nutrientes = produto.get("nutriments")
    if nutrientes is None:
        nutrientes = {}

    categorias = produto.get("categories_tags")
    if categorias is None:
        categorias = []

    # Calorias (se faltar kcal, calcula a partir de kJ)
    calorias_kcal = converter_numero(nutrientes.get("energy-kcal_100g"))
    if calorias_kcal is None:
        energia_kj = converter_numero(nutrientes.get("energy-kj_100g"))
        if energia_kj is not None:
            calorias_kcal = round(energia_kj / 4.184, 2)

    # Sódio (se faltar sódio, calcula a partir do sal)
    sodio = converter_numero(nutrientes.get("sodium_100g"))
    if sodio is None:
        sal = converter_numero(nutrientes.get("salt_100g"))
        if sal is not None:
            sodio = round(sal / 2.5, 4)

    gorduras_totais = converter_numero(nutrientes.get("fat_100g"))
    gorduras_saturadas = converter_numero(nutrientes.get("saturated-fat_100g"))
    carboidratos = converter_numero(nutrientes.get("carbohydrates_100g"))
    acucares = converter_numero(nutrientes.get("sugars_100g"))
    fibras = converter_numero(nutrientes.get("fiber_100g"))
    proteinas = converter_numero(nutrientes.get("proteins_100g"))

    # Se os 6 nutrientes principais vierem vazios, ignora o produto
    if (
        calorias_kcal is None
        and acucares is None
        and gorduras_saturadas is None
        and sodio is None
        and fibras is None
        and proteinas is None
    ):
        return None

    if "en:beverages" in categorias:
        eh_bebida = 1
    else:
        eh_bebida = 0

    nome = produto.get("product_name")
    if nome is None:
        nome = ""

    marca = produto.get("brands")
    if marca is None:
        marca = ""

    frutas_verduras = converter_numero(
        nutrientes.get("fruits-vegetables-nuts-estimate-from-ingredients_100g")
    )

    return {
        "codigo": str(codigo).strip(),
        "nome_produto": str(nome).strip(),
        "marca": str(marca).strip(),
        "nota_nutriscore": nota,
        "calorias_kcal_100g": calorias_kcal,
        "gorduras_totais_100g": gorduras_totais,
        "gorduras_saturadas_100g": gorduras_saturadas,
        "carboidratos_100g": carboidratos,
        "acucares_100g": acucares,
        "fibras_100g": fibras,
        "proteinas_100g": proteinas,
        "sodio_100g": sodio,
        "qtd_aditivos": converter_numero(produto.get("additives_n")),
        "grupo_nova": converter_numero(produto.get("nova_group")),
        "eh_bebida": eh_bebida,
        "frutas_verduras_oleaginosas_100g": frutas_verduras,
    }


# 5. Coleta todas as páginas das 5 notas e salva o CSV + metadados
def coletar_e_salvar():
    PASTA_DADOS.mkdir(parents=True, exist_ok=True)

    produtos_coletados = []
    codigos_vistos = set()  # guarda os códigos já salvos para evitar repetição

    total_disponivel_por_nota = {}
    coletados_por_nota = {"a": 0, "b": 0, "c": 0, "d": 0, "e": 0}
    descartados_invalidos = 0
    descartados_duplicados = 0
    requisicoes_feitas = 0

    for nota in NOTAS:
        for pagina in range(1, PAGINAS_POR_NOTA + 1):
            # Espera entre uma requisição e outra (não espera antes da primeira)
            if requisicoes_feitas > 0:
                time.sleep(PAUSA_SEGUNDOS)

            print(f"Buscando nota {nota.upper()} - página {pagina}/{PAGINAS_POR_NOTA}...")
            dados = buscar_pagina(nota, pagina)
            requisicoes_feitas += 1

            if dados is None:
                continue

            if pagina == 1:
                total_disponivel_por_nota[nota] = dados.get("count", 0)

            lista_produtos = dados.get("products")
            if not lista_produtos:
                break

            for produto in lista_produtos:
                linha = extrair_produto(produto)

                if linha is None:
                    descartados_invalidos += 1
                    continue

                if linha["codigo"] in codigos_vistos:
                    descartados_duplicados += 1
                    continue

                codigos_vistos.add(linha["codigo"])
                produtos_coletados.append(linha)
                coletados_por_nota[linha["nota_nutriscore"]] += 1

            # Se vieram menos produtos que o tamanho da página, acabaram as páginas
            if len(lista_produtos) < TAMANHO_PAGINA:
                break

    if len(produtos_coletados) == 0:
        print("Nenhum produto foi coletado. Verifique sua conexão e tente novamente.")
        return

    tabela = pandas.DataFrame(produtos_coletados)
    tabela.to_csv(ARQUIVO_CSV, index=False, encoding="utf-8")

    metadados = {
        "data_coleta_utc": datetime.now(timezone.utc).isoformat(),
        "fonte": "Open Food Facts API v2",
        "endpoint": URL_API,
        "pais": "brazil",
        "paginas_por_nota": PAGINAS_POR_NOTA,
        "tamanho_pagina": TAMANHO_PAGINA,
        "total_disponivel_por_nota": total_disponivel_por_nota,
        "coletados_por_nota": coletados_por_nota,
        "total_coletado": len(produtos_coletados),
        "descartados_invalidos": descartados_invalidos,
        "descartados_duplicados": descartados_duplicados,
        "colunas": list(tabela.columns),
    }

    with open(ARQUIVO_METADADOS, "w", encoding="utf-8") as arquivo:
        json.dump(metadados, arquivo, indent=2, ensure_ascii=False)

    print("\nColeta finalizada!")
    print("Total salvo:", len(produtos_coletados))
    print("Por nota:", coletados_por_nota)
    print("Descartados (inválidos/vazios):", descartados_invalidos)
    print("Descartados (duplicados):", descartados_duplicados)
    print("CSV salvo em:", ARQUIVO_CSV)
    print("Metadados salvos em:", ARQUIVO_METADADOS)


if __name__ == "__main__":
    coletar_e_salvar()
