"""Curated demo scenarios for VInsight AI.

These are UI/test prompts only. They do not create recommendations or bypass
Apriori/business rules.
"""

DEMO_SCENARIOS = [
    {
        "id": "bundle",
        "title": "Cari bundling",
        "intent": "BUNDLE_QUERY",
        "question": "Kentang Goreng cocok bundling dengan produk apa berdasarkan hasil analisis VInsight?",
        "description": "Menjelaskan kandidat bundle dari hasil Apriori yang sudah tersimpan.",
    },
    {
        "id": "promo",
        "title": "Cek promo",
        "intent": "PROMOTION_QUERY",
        "question": "Produk mana yang saat ini memiliki rekomendasi promo dan kenapa?",
        "description": "Menjelaskan penurunan penjualan dan batasan harga/margin promo.",
    },
    {
        "id": "product",
        "title": "Analisis produk",
        "intent": "PRODUCT_ANALYSIS",
        "question": "Bagaimana kondisi penjualan produk saya berdasarkan data VInsight 30 hari terakhir?",
        "description": "Merangkum fakta penjualan dan indikator yang tersedia tanpa mengarang angka.",
    },
    {
        "id": "summary",
        "title": "Ringkasan bisnis",
        "intent": "BUSINESS_SUMMARY",
        "question": "Berikan ringkasan kondisi bisnis UMKM saya berdasarkan data VInsight.",
        "description": "Menyatukan penjualan, bundling, promo, dan profitabilitas yang tersedia.",
    },
]


def get_demo_scenarios():
    return [dict(item) for item in DEMO_SCENARIOS]
