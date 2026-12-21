"""Turn validated VInsight recommendation references into safe UI actions.

The LLM never supplies URLs or performs mutations. IDs are matched against the
already validated UMKM-scoped context, then Flask generates the existing
read-only detail routes.
"""


def build_actionable_sources(result, context, url_builder):
    ids = {str(v) for v in result.get("recommendation_ids", [])}
    if not ids:
        return []

    intent = result.get("intent")
    collections = []
    if intent == "BUNDLE_QUERY":
        collections = [("bundling", context.get("rekomendasi_bundling", []))]
    elif intent == "PROMOTION_QUERY":
        collections = [("promo", context.get("rekomendasi_promo", []))]
    else:
        collections = [
            ("bundling", context.get("rekomendasi_bundling", [])),
            ("promo", context.get("rekomendasi_promo", [])),
        ]

    sources = []
    seen = set()
    for source_type, items in collections:
        for item in items or []:
            rid = str(item.get("rekomendasi_id", ""))
            if rid not in ids or (source_type, rid) in seen:
                continue
            seen.add((source_type, rid))
            if source_type == "bundling":
                names = [p.get("nama") for p in item.get("produk", []) if p.get("nama")]
                title = " + ".join(names) or "Rekomendasi bundling"
                url = url_builder("rekomendasi.detail", rekom_id=rid)
                metrics = {
                    "support": item.get("support"),
                    "confidence": item.get("confidence"),
                    "lift": item.get("lift"),
                    "harga_bundle": item.get("harga_bundle"),
                    "margin_bundle_persen": item.get("margin_bundle_persen"),
                    "status": item.get("status"),
                }
            else:
                product = item.get("produk") or {}
                title = product.get("nama") or "Rekomendasi promo"
                url = url_builder("rekomendasi.promo_produk_detail", rekom_id=rid)
                metrics = {
                    "penurunan_persen": item.get("penurunan_persen"),
                    "diskon_persen_usulan": item.get("diskon_persen_usulan"),
                    "harga_setelah_diskon": item.get("harga_setelah_diskon"),
                    "status": item.get("status"),
                }
            sources.append({
                "type": source_type,
                "rekomendasi_id": rid,
                "title": title,
                "url": url,
                "metrics": metrics,
            })
    return sources
