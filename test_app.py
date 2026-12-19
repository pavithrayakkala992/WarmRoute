import unittest, tempfile, importlib.util
from pathlib import Path

class WarmRouteTests(unittest.TestCase):
    def test_urgency_order_values(self):
        spec = importlib.util.spec_from_file_location("warmroute_app", Path(__file__).with_name("app.py"))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        self.assertGreater(mod.urgency_score("Critical"), mod.urgency_score("High"))
        self.assertGreater(mod.urgency_score("High"), mod.urgency_score("Medium"))
        self.assertGreater(mod.urgency_score("Medium"), mod.urgency_score("Low"))

if __name__ == "__main__": unittest.main()
