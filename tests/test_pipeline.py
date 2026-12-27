"""Run with: python3 -m unittest discover tests"""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from bs4 import BeautifulSoup

import download_sources
import run_pipeline
import scrape_faction

RANGED_HEADER = '<tr class="x wsHeaderRow"><td>RANGED WEAPONS</td><td>Rng</td></tr>'
MELEE_HEADER = '<tr class="x wsHeaderRow"><td>MELEE WEAPONS</td><td></td></tr>'


def data(name, *stats):
    cells = "".join(f"<td>{s}</td>" for s in stats)
    return (
        f'<tbody class="bkg"><tr><td colspan="7">{name}</td></tr>'
        f"<tr><td></td><td></td><td>{name}</td>{cells}</tr></tbody>"
    )


PISTOL = data("Pistol [Crit (Auto-wound)]", '10"', "D6", "3+", "3+", "1", "1")
BLADE = data("Blade", "4", "4+", "2+", "-", "D3+3")


def weapons(rows):
    soup = BeautifulSoup(f'<div><table class="wTable">{rows}</table></div>', "html.parser")
    return scrape_faction.extract_weapons(soup.div, scrape_faction.ScrapeReport("test"))


def unit(name, count=1, save=4):
    return {"faction": "F", "name": name, "save": save, "ward": None, "weapons": [{}] * count}


class ScrapeWeapons(unittest.TestCase):
    def check(self, rows):
        pistol, blade = weapons(rows)
        self.assertEqual(
            pistol,
            {"name": "Pistol", "range": '10"', "attack": "D6", "to_hit": 3, "to_wound": 3,
             "rend": -1, "damage": "1", "crit_hit": {"type": "auto_wound"},
             "companion": False},
        )
        self.assertIsNone(blade["range"])
        self.assertEqual((blade["rend"], blade["damage"]), (0, "D3+3"))

    def test_raw_page_with_headers_directly_in_table(self):
        self.check(RANGED_HEADER + PISTOL + MELEE_HEADER + BLADE)

    def test_browser_saved_page_with_headers_in_tbody(self):
        self.check(
            f"<tbody>{RANGED_HEADER}</tbody>{PISTOL}<tbody>{MELEE_HEADER}</tbody>{BLADE}"
        )


class Companion(unittest.TestCase):
    def test_found_next_to_other_abilities(self):
        for name in ("Fangs [ Companion ]", "Fangs [Crit (Mortal), Companion]",
                     "Fangs [Crit (Mortal)] [Companion]"):
            self.assertTrue(scrape_faction.is_companion(name), name)
        self.assertFalse(scrape_faction.is_companion("Companion Blade [Charge (+1 Damage)]"))


class WeaponAbilities(unittest.TestCase):
    def test_charge_and_anti_abilities_are_kept_as_text(self):
        rows = (
            MELEE_HEADER
            + data("Blade [Charge (+1 Damage)]", "4", "4+", "2+", "-", "1")
            + data("Claw [Anti-INFANTRY (+1 Rend)]", "5", "4+", "3+", "1", "1")
        )
        blade, claw = weapons(rows)
        self.assertEqual(blade["ability"], "Charge (+1 Damage)")
        self.assertIsNone(blade["crit_hit"])
        self.assertEqual(claw["ability"], "Anti-INFANTRY (+1 Rend)")

    def test_crit_is_found_after_another_ability(self):
        text = "Blade [Charge (+1 Damage)] [Crit (Mortal)]"
        self.assertEqual(scrape_faction.parse_crit(text), {"type": "mortal_wounds", "value": None})
        self.assertEqual(scrape_faction.parse_ability(text), "Charge (+1 Damage)")

    def test_mortal_on_hit_overrides(self):
        for name, damage in (
            ("Warp Lightning Blast", "1"),
            ("Cometstrike Sceptre", "D3"),
            ("Searing Beam of Light", "D3"),
        ):
            rows = RANGED_HEADER + data(name, '18"', "1", "2+")
            weapon = weapons(rows)[0]
            self.assertTrue(weapon.get("mortal_on_hit"), name)
            self.assertEqual(weapon["damage"], damage)


class FactionUrls(unittest.TestCase):
    def test_url_override_and_default(self):
        self.assertEqual(
            download_sources.source_url(
                {"slug": "endless-spells", "url": "https://wahapedia.ru/aos4/factions/endless-spells/"}
            ),
            "https://wahapedia.ru/aos4/factions/endless-spells/",
        )
        self.assertEqual(
            download_sources.source_url({"slug": "skaven"}),
            "https://wahapedia.ru/aos4/factions/skaven/warscrolls.html",
        )


class Validate(unittest.TestCase):
    def errors(self, units):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"units": units}, f)
            return scrape_faction.validate_intermediate(path)

    def make(self, **weapon):
        base = {"name": "W", "range": None, "attack": "2", "to_hit": 3, "to_wound": 3,
                "rend": 0, "damage": "1", "crit_hit": None, "companion": False}
        return {**unit("U"), "id": "u", "weapons": [{**base, **weapon}]}

    def test_accepts_good_unit(self):
        self.assertEqual(self.errors([self.make(damage="D3+3")]), [])

    def test_rejects_unrollable_damage(self):
        self.assertIn("dice expression", self.errors([self.make(damage="See below")])[0])

    def test_rejects_faction_without_weapons(self):
        self.assertIn("no weapons", self.errors([{**unit("U"), "id": "u", "weapons": []}])[0])

    def test_rejects_empty_faction(self):
        self.assertIn("no units", self.errors([])[0])


class Compare(unittest.TestCase):
    def test_lists_changes(self):
        lines, shrunk = run_pipeline.compare(
            [unit("A"), unit("B")], [unit("A", save=3), unit("C")]
        )
        self.assertEqual(lines, ["+ F: C", "- F: B", "~ F: A (save 4 → 3)"])
        self.assertEqual(shrunk, [])

    def test_ignores_unused_crit_value(self):
        old, new = unit("A"), unit("A")
        old["weapons"] = [{"crit_hit": {"type": "mortal_wounds", "value": None}}]
        new["weapons"] = [{"crit_hit": {"type": "mortal_wounds"}}]
        self.assertEqual(run_pipeline.compare([old], [new]), ([], []))

    def test_flags_large_weapon_loss(self):
        _, shrunk = run_pipeline.compare([unit("A", 10)], [unit("A", 1)])
        self.assertEqual(shrunk, ["F: weapons 10 → 1"])


class Deploy(unittest.TestCase):
    def run_deploy(self, ok):
        with tempfile.TemporaryDirectory() as tmp:
            new, dest = os.path.join(tmp, "new"), os.path.join(tmp, "units.json")
            for path, text in ((new, "new"), (dest, "old")):
                with open(path, "w") as f:
                    f.write(text)
            result = run_pipeline.deploy(new, dest, lambda: ok)
            with open(dest) as f:
                return result, f.read(), sorted(os.listdir(tmp))

    def test_success_replaces_data(self):
        self.assertEqual(self.run_deploy(True), (True, "new", ["new", "units.json"]))

    def test_failed_verification_restores_data(self):
        self.assertEqual(self.run_deploy(False), (False, "old", ["new", "units.json"]))


if __name__ == "__main__":
    unittest.main()
