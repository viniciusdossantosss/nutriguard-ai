import httpx

url = "https://world.openfoodfacts.org/api/v2/search"
headers = {"User-Agent": "NutriGuardAI/1.0"}
params = {
    "countries_tags_en": "brazil",
    "nutrition_grades_tags": "a",
    "page_size": 3,
}

resposta = httpx.get(url, headers=headers, params=params, timeout=30)
print("Status:", resposta.status_code)

dados = resposta.json()
print("Total encontrado:", dados["count"])

primeiro = dados["products"][0]
print("Nome:", primeiro.get("product_name"))
print("Nota:", primeiro.get("nutriscore_grade"))

nutrientes = primeiro.get("nutriments", {})
print("kcal/100g:", nutrientes.get("energy-kcal_100g"))
print("açúcar/100g:", nutrientes.get("sugars_100g"))
print("sódio/100g:", nutrientes.get("sodium_100g"))