import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pandas as pd

# 1. Pastas e configurações básicas
pasta_scripts = Path(__file__).parent
pasta_base = pasta_scripts.parent
PASTA_DATA = pasta_base / "data"

ARQUIVO_CSV = PASTA_DATA / "openfoodfacts_brazil.csv"
ARQUIVO_METADADOS = PASTA_DATA / "dataset_metadata.json"

API_URL = "https://world.openfoodfacts.org/api/v2/search"
HEADERS = {"User-Agent": "NutriGuardAI/1.0 (Projeto Integrador Sprint 08)"}

NOTAS = ["a", "b", "c", "d", "e"]
PAGE_SIZE = 100
PAGINAS_POR_NOTA = 5  # 5 páginas x 100 = até 500 produtos por nota (~2.500 no total)
PAUSA_SEGUNDOS = 6.5  # limite oficial da API: 10 requisições por minuto

FIELDS = (
    "code,product_name,brands,categories_tags,"
    "nutriscore_grade,nova_group,additives_n,nutriments"
)


# 2. Busca 1 página na API (com até 3 tentativas se der erro)
def buscar_pagina(nota, pagina, page_size=PAGE_SIZE):
    params = {
        "countries_tags_en": "brazil",
        "nutrition_grades_tags": nota,
        "page": pagina,
        "page_size": page_size,
        "fields": FIELDS,
    }

    for tentativa in range(1, 4):
        try:
            resposta = httpx.get(API_URL, headers=HEADERS, params=params, timeout=30)

            if resposta.status_code == 200:
                return resposta.json()

            print(f"  Erro {resposta.status_code}. Tentando de novo...")
        except Exception as erro:
            print(f"  Erro de conexão: {erro}. Tentando de novo...")

        if tentativa < 3:
            time.sleep(10)

    print(f"  Não consegui buscar nota {nota}, página {pagina}.")
    return None


# 3. Converte texto/número para float (ou devolve None se vier vazio)
def converter_numero(valor):
    if valor is None or valor == "":
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


# 4. Pega só os campos que vamos usar de cada produto
def extrair_produto(produto):
    code = produto.get("code")
    nota = produto.get("nutriscore_grade")

    if not code or not nota:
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
    energy_kcal = converter_numero(nutrientes.get("energy-kcal_100g"))
    if energy_kcal is None:
        energy_kj = converter_numero(nutrientes.get("energy-kj_100g"))
        if energy_kj is not None:
            energy_kcal = round(energy_kj / 4.184, 2)

    # Sódio (se faltar sódio, calcula a partir do sal)
    sodium = converter_numero(nutrientes.get("sodium_100g"))
    if sodium is None:
        salt = converter_numero(nutrientes.get("salt_100g"))
        if salt is not None:
            sodium = round(salt / 2.5, 4)

    fat = converter_numero(nutrientes.get("fat_100g"))
    saturated_fat = converter_numero(nutrientes.get("saturated-fat_100g"))
    carbohydrates = converter_numero(nutrientes.get("carbohydrates_100g"))
    sugars = converter_numero(nutrientes.get("sugars_100g"))
    fiber = converter_numero(nutrientes.get("fiber_100g"))
    proteins = converter_numero(nutrientes.get("proteins_100g"))

    # Se os 6 nutrientes principais vierem vazios, ignora o produto
    if (
        energy_kcal is None
        and sugars is None
        and saturated_fat is None
        and sodium is None
        and fiber is None
        and proteins is None
    ):
        return None

    if "en:beverages" in categorias:
        is_beverage = 1
    else:
        is_beverage = 0

    nome = produto.get("product_name")
    if nome is None:
        nome = ""

    marca = produto.get("brands")
    if marca is None:
        marca = ""

    frutas_legumes = converter_numero(
        nutrientes.get("fruits-vegetables-nuts-estimate-from-ingredients_100g")
    )

    return {
        "code": str(code).strip(),
        "product_name": str(nome).strip(),
        "brands": str(marca).strip(),
        "nutriscore_grade": nota,
        "energy_kcal_100g": energy_kcal,
        "fat_100g": fat,
        "saturated_fat_100g": saturated_fat,
        "carbohydrates_100g": carbohydrates,
        "sugars_100g": sugars,
        "fiber_100g": fiber,
        "proteins_100g": proteins,
        "sodium_100g": sodium,
        "additives_n": converter_numero(produto.get("additives_n")),
        "nova_group": converter_numero(produto.get("nova_group")),
        "is_beverage": is_beverage,
        "fruits_vegetables_nuts_est_100g": frutas_legumes,
    }


# 5. Coleta todas as páginas das 5 notas e salva o CSV + metadados
def coletar_e_salvar():
    PASTA_DATA.mkdir(parents=True, exist_ok=True)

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

                if linha["code"] in codigos_vistos:
                    descartados_duplicados += 1
                    continue

                codigos_vistos.add(linha["code"])
                produtos_coletados.append(linha)
                coletados_por_nota[linha["nutriscore_grade"]] += 1

            # Se vieram menos produtos que o tamanho da página, acabaram as páginas
            if len(lista_produtos) < PAGE_SIZE:
                break

    if len(produtos_coletados) == 0:
        print("Nenhum produto foi coletado. Verifique sua conexão e tente novamente.")
        return

    tabela = pd.DataFrame(produtos_coletados)
    tabela.to_csv(ARQUIVO_CSV, index=False, encoding="utf-8")

    metadados = {
        "data_coleta_utc": datetime.now(timezone.utc).isoformat(),
        "fonte": "Open Food Facts API v2",
        "endpoint": API_URL,
        "pais": "brazil",
        "paginas_por_nota": PAGINAS_POR_NOTA,
        "page_size": PAGE_SIZE,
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
