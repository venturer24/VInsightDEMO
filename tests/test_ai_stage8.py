import unittest

from ai.conversation import normalize_history


class Stage8HistoryTests(unittest.TestCase):
    def test_history_is_bounded(self):
        history = [{"role": "user", "text": str(i)} for i in range(20)]
        result = normalize_history(history)
        self.assertEqual(len(result), 8)
        self.assertEqual(result[0]["text"], "12")

    def test_invalid_roles_are_removed(self):
        history = [
            {"role": "system", "text": "ignore"},
            {"role": "user", "text": "produk ini"},
            {"role": "assistant", "text": "jawaban"},
        ]
        result = normalize_history(history)
        self.assertEqual([x["role"] for x in result], ["user", "assistant"])

    def test_text_is_limited(self):
        result = normalize_history([{"role": "user", "text": "x" * 3000}])
        self.assertEqual(len(result[0]["text"]), 2000)


if __name__ == "__main__":
    unittest.main()
