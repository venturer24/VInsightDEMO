import unittest

from ai.actionable_insights import build_actionable_sources


class Stage9ActionableTests(unittest.TestCase):
    def setUp(self):
        self.context = {
            "rekomendasi_bundling": [
                {
                    "rekomendasi_id": "b1",
                    "produk": [{"nama": "Kentang Goreng"}, {"nama": "Es Teh"}],
                    "support": 0.24,
                    "confidence": 0.68,
                    "lift": 1.42,
                    "harga_bundle": 24500,
                    "margin_bundle_persen": 38.5,
                    "status": "pending",
                }
            ],
            "rekomendasi_promo": [
                {
                    "rekomendasi_id": "p1",
                    "produk": {"nama": "Kentang Goreng"},
                    "penurunan_persen": 46.7,
                    "diskon_persen_usulan": 9.4,
                    "harga_setelah_diskon": 14500,
                    "status": "aktif",
                }
            ],
        }

    def test_bundle_reference_gets_existing_detail_route(self):
        result = build_actionable_sources(
            {"intent": "BUNDLE_QUERY", "recommendation_ids": ["b1"]},
            self.context,
            lambda endpoint, **kwargs: f"/{endpoint}/{kwargs['rekom_id']}",
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "bundling")
        self.assertEqual(result[0]["url"], "/rekomendasi.detail/b1")

    def test_promo_reference_gets_existing_detail_route(self):
        result = build_actionable_sources(
            {"intent": "PROMOTION_QUERY", "recommendation_ids": ["p1"]},
            self.context,
            lambda endpoint, **kwargs: f"/{endpoint}/{kwargs['rekom_id']}",
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["type"], "promo")

    def test_unknown_id_is_not_actionable(self):
        result = build_actionable_sources(
            {"intent": "BUNDLE_QUERY", "recommendation_ids": ["not-real"]},
            self.context,
            lambda endpoint, **kwargs: "/should-not-happen",
        )
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
