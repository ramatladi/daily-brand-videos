import unittest

from .commerce import FEATURED, extract_facts, product_url, review_plan
from .editorial import verify_brand_editorial


class CommerceTests(unittest.TestCase):
    def test_verified_listing_has_three_distinct_substantive_facts(self):
        title = "Dell Pro 16 Plus Notebook, Intel Core Ultra 5 236V, 16GB RAM, 512GB SSD"
        facts = extract_facts(title, "", "")
        self.assertEqual([fact["value"] for fact in facts], ["Intel Core Ultra 5 236V", "16GB RAM", "512GB SSD"])
        self.assertTrue(all(fact["evidence"] == "Product title" for fact in facts))
        plan = review_plan({"url": FEATURED, "title": title, "facts": facts, "mpn": "BTO201_PB16250_EMEA"})
        verify_brand_editorial(plan)
        self.assertEqual(plan["qa"]["observed_substantive_spec_count"], 3)
        self.assertEqual(plan["qa"]["review_method"], "Published specifications")
        self.assertNotEqual(plan["short"]["title"], plan["video"]["title"])
        self.assertNotIn("we tested", str(plan).lower())
        self.assertIn("BTO201_PB16250_EMEA", plan["video"]["description"])

    def test_identity_condition_and_warranty_are_not_technical_specs(self):
        with self.assertRaisesRegex(ValueError, "three substantive"):
            extract_facts("Acer VN2595G AL22A Desktop PC", "New and sealed", "Brand Acer. MPN DT.R4ZEA.004. Standard warranty.")

    def test_visible_spec_definitions_and_product_heading_can_be_combined(self):
        title = "Dell Pro 16 Plus Notebook, Core Ultra 5 236V, 16GB RAM, 512GB SSD"
        facts = extract_facts(title, "", "", [("Processor", "Intel Core Ultra 5 236V"), ("Internal memory type", "LPDDR5X-SDRAM"), ("Storage media", "SSD")])
        self.assertEqual([(fact["value"], fact["evidence"]) for fact in facts], [
            ("Intel Core Ultra 5 236V", "Specifications"), ("16GB RAM", "Product title"), ("512GB SSD", "Product title"),
        ])

    def test_accepts_only_brand_exact_product_routes(self):
        self.assertEqual(product_url(FEATURED + "?campaign=example"), FEATURED)
        self.assertIsNone(product_url("https://tenthcommerce.com.example/p/test/"))
        self.assertIsNone(product_url("https://tenthcommerce.com/cart/"))
        self.assertIsNone(product_url("https://tenthcommerce.com/#products"))
