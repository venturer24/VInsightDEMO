import unittest

from ai.response_validator import validate_and_normalize


class TestAIStage6Grounding(unittest.TestCase):
    def setUp(self):
        self.context = {
            "produk": {"items": [
                {"id": "p1", "nama": "Kentang Goreng"},
                {"id": "p2", "nama": "Es Teh"},
            ]},
            "rekomendasi_bundling": [
                {"rekomendasi_id": "r1", "produk": [{"nama": "Kentang Goreng"}, {"nama": "Es Teh"}]}
            ],
            "rekomendasi_promo": [
                {"rekomendasi_id": "r2", "produk": {"nama": "Kentang Goreng"}}
            ],
        }

    def test_reject_unknown_product_and_recommendation(self):
        response = {
            "intent": "BUNDLE_QUERY",
            "answer": "Jawaban grounded.",
            "related_products": ["Es Teh", "Produk Rekaan"],
            "recommendation_ids": ["r1", "other-umkm-id"],
            "facts": ["support 0.24"],
        }
        normalized = validate_and_normalize(response, self.context)
        self.assertEqual(normalized["related_products"], ["Es Teh"])
        self.assertEqual(normalized["recommendation_ids"], ["r1"])
        self.assertTrue(normalized["grounding"]["validated"])

    def test_unknown_intent_is_normalized(self):
        normalized = validate_and_normalize(
            {"intent": "MAKE_UP_A_NEW_INTENT", "answer": "Jawaban."},
            self.context,
        )
        self.assertEqual(normalized["intent"], "UNKNOWN")

    def test_empty_answer_is_rejected(self):
        with self.assertRaises(ValueError):
            validate_and_normalize({"intent": "BUNDLE_QUERY", "answer": ""}, self.context)

    def test_recommendation_id_is_scoped_to_context(self):
        normalized = validate_and_normalize(
            {
                "intent": "PROMOTION_QUERY",
                "answer": "Kentang memiliki rekomendasi promo.",
                "recommendation_ids": ["r2", "r999"],
                "related_products": ["Kentang Goreng"],
            },
            self.context,
        )
        self.assertEqual(normalized["recommendation_ids"], ["r2"])


if __name__ == "__main__":
    unittest.main()

class TestStage7DemoScenarios(unittest.TestCase):
    def test_four_core_demo_intents_exist(self):
        from ai.demo_scenarios import get_demo_scenarios
        scenarios = get_demo_scenarios()
        self.assertEqual(len(scenarios), 4)
        intents = {item["intent"] for item in scenarios}
        self.assertEqual(intents, {
            "BUNDLE_QUERY",
            "PROMOTION_QUERY",
            "PRODUCT_ANALYSIS",
            "BUSINESS_SUMMARY",
        })
        for item in scenarios:
            self.assertTrue(item["question"])
            self.assertTrue(item["description"])
