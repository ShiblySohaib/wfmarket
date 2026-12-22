from unittest import mock

from django.test import TestCase

from sources.models import SourceBalance

from .models import Item, make_slug

CATALOG = [
    {"name": "Teleport Rush", "slug": "teleport_rush", "category": "mod"},
    {"name": "Companion Weapon Riven Mod (Veiled)", "slug": "companion_weapon_riven_mod_veiled", "category": "mod"},
    {"name": "Blood Forge", "slug": "blood_forge", "category": "mod"},
]


class InventoryTests(TestCase):
    def setUp(self):
        self.source = SourceBalance.objects.create(source_name="red veil", balance=100)
        patch = mock.patch("market.catalog._items", CATALOG)
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, url, data=None):
        return self.client.post(url, data or {}, content_type="application/json")

    def test_add_edit_delete(self):
        item = self.post("/add/", {"name": " Blood  Forge ", "category": "mod", "price": "25000", "source_ids": [self.source.id]}).json()["item"]
        self.assertEqual((item["name"], item["slug"], item["quantity"], item["sources"]), ("Blood Forge", "blood_forge", 1, [self.source.id]))
        item = self.post(f"/edit/{item['id']}/", {"name": "teleport rush", "quantity": "0", "price": "", "source_ids": []}).json()["item"]
        self.assertEqual((item["slug"], item["quantity"], item["price"], item["sources"]), ("teleport_rush", 0, None, []))
        self.assertTrue(self.post(f"/delete/{item['id']}/").json()["success"])
        self.assertFalse(Item.objects.exists())

    def test_form_encoded_add_still_works(self):
        response = self.client.post("/add/", {"name": "X", "category": "mod", "source_ids": [self.source.id]})
        self.assertEqual(response.json()["item"]["sources"], [self.source.id])

    def test_bad_input_is_explained(self):
        self.post("/add/", {"name": "Blood Forge", "category": "mod"})
        for data in ({"name": ""}, {"name": "blood forge"}, {"name": "A", "quantity": "-1"}, {"name": "A", "price": "abc"}):
            response = self.post("/add/", {"category": "mod", **data})
            self.assertEqual(response.status_code, 400, data)
            self.assertTrue(response.json()["error"])
        self.assertEqual(Item.objects.count(), 1)

    def test_quantity(self):
        item = Item.objects.create(name="A", category="mod")
        self.assertEqual(self.post(f"/quantity/{item.id}/", {"quantity": 0}).json()["item"]["quantity"], 0)
        self.assertEqual(self.post(f"/quantity/{item.id}/", {"quantity": -1}).status_code, 400)

    def test_match_names_repairs_market_ids(self):
        Item.objects.create(name="Teleport Rush", slug="fatal_teleport", category="mod")
        Item.objects.create(name="blood forge", slug="blood_forge", category="mod")
        Item.objects.create(name="Made Up", category="misc")
        with mock.patch("inventory.views.get_catalog", return_value=CATALOG):
            result = self.post("/match-names/").json()
        self.assertEqual(result["unknown"], ["Made Up"])
        self.assertEqual(Item.objects.get(name="Teleport Rush").slug, "teleport_rush")
        self.assertTrue(Item.objects.filter(name="Blood Forge").exists())

    def test_make_slug(self):
        self.assertEqual(make_slug("Calm & Frenzy"), "calm_and_frenzy")
        self.assertEqual(make_slug("Companion Weapon Riven Mod (Veiled)"), "companion_weapon_riven_mod_veiled")


class SourceTests(TestCase):
    def test_balance_can_be_zero_and_partial_edits_keep_the_rest(self):
        source = SourceBalance.objects.create(source_name="simaris", balance=500)
        url = f"/sources/edit/{source.id}/"
        saved = self.client.post(url, {"balance": 0}, content_type="application/json").json()
        self.assertEqual((saved["source_name"], saved["balance"]), ("simaris", 0))
        self.assertEqual(self.client.post(url, {"balance": "46,000"}, content_type="application/json").json()["balance"], 46000)
        self.assertEqual(self.client.post(url, {"balance": -1}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.delete(f"/sources/delete/{source.id}/").status_code, 200)
