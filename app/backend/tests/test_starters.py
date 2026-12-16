"""The shipped starter patterns: complete, honest, and with counts that come out right.

Each pattern is worked here on paper, stitch by stitch, from its instructions: every stitch has
to have a place in the row below. The numbers that come out are compared with those in the text.
"""
import hashlib
import json
import re
import unittest
from pathlib import Path

SEEDS = Path(__file__).resolve().parents[1] / "app" / "community" / "seeds"
MANIFEST = json.loads((SEEDS / "manifest.json").read_text(encoding="utf-8"))
TERMS = (SEEDS / "TERMS.txt").read_text(encoding="utf-8").strip()
# A shipped version never changes, because people have copies of it. Change the text: add a version, and its line here.
RELEASED = {
    ("stitch-studio/sc-mug-rug", 1): "5bbd21a3aa8f003ed419292a186d3fab92d0a36b50df08b6c3c904fa0b571049",
    ("stitch-studio/moss-dishcloth", 1): "5acb357f4f846e8248ca384a27b722802be4cc128388d440332ba7501ea9383e",
    ("stitch-studio/granny-square", 1): "3ae86b3bb8c6cc788e59fd7452558a1bb25a114fd2832ca203a90280044eef6b",
    ("stitch-studio/ribbed-headband", 1): "d7a381a75dc55f8f41d64c651be2bdbe7b9a3588e92d6a377cb86a4a8d81e010",
    ("stitch-studio/drawstring-pouch", 1): "ceb75b37b063ebe68b70e1d457d514e3b8ce7483bfb6c6c6fc273c0152444e56",
    ("stitch-studio/amigurumi-ball", 1): "a3edfb1813db730106d2f922d94ee3e4ef15eec6856b5fb6752fe4c997ab315b",
}


def text(name: str) -> str:
    return (SEEDS / f"{name}.md").read_text(encoding="utf-8")


def step(content: str, name: str) -> str:
    """The one numbered line that begins with this name."""
    [found] = [line for line in content.splitlines() if re.match(rf"\d+\. \*\*{re.escape(name)}", line)]
    return found


def told(line: str) -> list[int]:
    """The numbers of the count at the end of a step."""
    return [int(number) for number in re.findall(r"\d+(?! ?-)(?=[ )])", re.findall(r"\*\(([^*]+\))\*", line)[-1].replace("ch-1", "ch").replace("ch-2", "ch"))]


class Work:
    """Flat work with a count of what each stitch is worked into."""

    def __init__(self, below: int):
        self.below, self.used, self.made = below, 0, 0

    def into(self, places: int, each: int = 1):
        self.used += places
        self.made += places * each
        return self

    def skip(self, places: int):
        self.used += places
        return self

    def end(self) -> int:
        assert self.used == self.below, f"{self.used} of {self.below} places used"
        return self.made


class StarterTests(unittest.TestCase):
    def test_every_entry_is_complete_and_says_what_is_not_known(self):
        self.assertEqual({(entry["id"], entry["version"]) for entry in MANIFEST["entries"]}, set(RELEASED))
        self.assertEqual({path.name for path in SEEDS.iterdir()}, {"manifest.json", "TERMS.txt", *(entry["file"] for entry in MANIFEST["entries"])})
        self.assertEqual((MANIFEST["attribution"], MANIFEST["language"], MANIFEST["craft"], MANIFEST["terms_name"], MANIFEST["details"]["terminology"]),
                         ("Stitch Studio starter collection", "en", "crochet", "MIT License", "us"))
        for entry in MANIFEST["entries"]:
            with self.subTest(entry["id"]):
                data = (SEEDS / entry["file"]).read_bytes()
                content = data.decode("utf-8")
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
                self.assertEqual(entry["sha256"], RELEASED[entry["id"], entry["version"]])
                self.assertIs(entry["tested"], False)
                self.assertEqual(content.splitlines()[0], f"# {entry['title']}")
                for part in ("**Not physically tested.**", "depends on your yarn, your hook and your gauge", "**Terms:** US crochet terms, English", "## Materials and hook",
                             "## Gauge and size", "has not been measured", "## Abbreviations (US terms)", "## Instructions", "## Finishing", "## Attribution and terms",
                             "Stitch Studio starter collection, version 1", TERMS):
                    self.assertEqual(content.count(part), 1, part)
                self.assertRegex(content, r"## How the (rows turn|rounds join|rounds go)")
                self.assertNotRegex(content, r"https?://|!\[|<\w+")
                self.assertNotRegex(content.split("## Attribution")[0], r"(?i)\b\d+ ?(m|g|yd|yards|metres|meters|grams|oz)\b|\d+ (sts|stitches|sc) (and \d+ rows )?= ")   # no invented amounts or gauge
                self.assertTrue(all(entry["details"][key] for key in ("difficulty", "materials", "hook_sizes", "gauge", "dimensions")))
                # Steps are numbered without a gap, and every short word that is used is explained.
                numbers = [int(number) for number in re.findall(r"^(\d+)\. ", content, re.M)]
                self.assertEqual(numbers, list(range(1, len(numbers) + 1)))
                explained = re.search(r"## Abbreviations.*?\n\n(.*?)\n\n", content, re.S)[1].lower()
                worked = content.split("## Instructions")[1].split("## Attribution")[0].lower()
                for short in ("ch", "sc", "dc", "inc", "dec", "blo", "sts", "sl st", "ch-1 sp", "ch-2 sp"):
                    if re.search(rf"(?<![\w-]){short}(?![\w-])", worked):
                        self.assertRegex(explained, rf"(?<![\w-]){short}(?![\w-])", short)

    def test_the_mug_rug(self):
        content = text("mug-rug")
        row = Work(17 - 1).into(16).end()
        self.assertEqual(told(step(content, "Row 1:")), [row])
        self.assertEqual(told(step(content, "Rows 2–18:")), [Work(row).into(16).end()])
        top, side = Work(16).into(1, 3).into(14).into(1, 3).end(), Work(18).skip(1).into(16).skip(1).end()
        self.assertEqual([told(step(content, name))[0] for name in ("Top edge:", "First side:", "Bottom edge:", "Second side:")], [top, side, top, side])
        self.assertEqual(told(step(content, "Join:")), [2 * (top + side)])

    def test_the_dishcloth(self):
        content = text("moss-dishcloth")
        chains = 32
        worked = [4, *range(6, 6 + 2 * 14, 2)]   # counted from the hook: the 4th, then every second one
        self.assertEqual(worked[-1], chains)   # the last one is the first that was made
        sc, spaces = len(worked), 14
        self.assertEqual(told(step(content, "Row 1:"))[:2], [sc, spaces])
        self.assertEqual(sc, chains // 2 - 1)   # the rule for other widths
        for _ in range(2, 31):   # one sc in the first space, 13 more, one in the turning space
            row = Work(spaces + 1).into(1).into(13).into(1).end()
            self.assertEqual((row, 13 + 1), (sc, spaces))
        self.assertEqual(told(step(content, "Row 2:")), [sc, spaces])
        self.assertEqual(told(step(content, "Rows 3–30:")), [sc, spaces])
        top = Work(sc + spaces + 1).skip(1).into(14).into(14).skip(1).end()   # the two that are skipped here have the corners
        side = Work(30).skip(1).into(28).skip(1).end()
        bottom = Work(chains).skip(1).into(28).skip(3).end()
        self.assertEqual([told(step(content, name))[0] for name in ("Top:", "First side:", "Bottom:", "Second side:")], [top, side, bottom, side])
        self.assertEqual(told(step(content, "Join:"))[0], top + bottom + 2 * side + 4 * 2)

    def test_the_granny_square(self):
        content = text("granny-square")
        round_ = ["3dc", "corner"] * 4   # Round 1, as it goes around
        counts = []
        for number in range(1, 5):
            if number > 1:
                following = []
                for place in round_:
                    following += {"3dc": [], "corner": ["3dc", "corner", "3dc"], "ch1": ["3dc"]}[place]
                round_ = []
                for index, place in enumerate(following):   # ch 1 between two groups that have no corner between them
                    round_.append(place)
                    if place == following[(index + 1) % len(following)] == "3dc":
                        round_.append("ch1")
            groups, corners, spaces = (round_.count(name) for name in ("3dc", "corner", "ch1"))
            self.assertEqual((groups, corners, spaces), (4 * number, 4, 4 * (number - 1)))
            counts.append([groups, 3 * groups, corners, *([spaces] if spaces else [])])
        self.assertEqual([told(step(content, f"Round {number}:")) for number in range(1, 5)], counts)
        edge = 3 * groups + spaces + 2 * corners
        self.assertEqual(told(step(content, "Round 5:")), [edge, 4])
        self.assertIn(f"each side has {edge // 4} sc from corner space to corner space", content)

    def test_the_headband(self):
        content = text("ribbed-headband")
        row = Work(13 - 1).into(12).end()
        for name in ("Row 1:", "Row 2:", "Next rows:"):
            self.assertEqual(told(step(content, name)), [Work(row).into(12).end()])
        self.assertIn(f"{row} stitches against {row}", content)
        self.assertIn(f"*({row} sl st)*", content)
        self.assertIn("even number of rows", content)

    def test_the_pouch(self):
        content = text("drawstring-pouch")
        row = Work(21 - 1).into(20).end()
        self.assertEqual((told(step(content, "Row 1:")), told(step(content, "Rows 2–20:"))), ([row], [row]))
        holes = Work(row).into(3)
        left = holes.used
        for _ in range(4):
            holes.skip(2).into(2)
        right = row - holes.used + 2   # the last two stitches of the repeat and the last one of the row
        holes.into(1)
        self.assertEqual(told(step(content, "Row 21 (holes):")), [holes.end(), 4])
        self.assertEqual(left, right)   # the same distance from both edges, so the holes of two panels lie over each other
        self.assertEqual(told(step(content, "Row 22:")), [holes.made + 4 * 2])
        self.assertEqual(holes.made + 4 * 2, row)
        self.assertEqual(told(step(content, "Rows 23–24:")), [row])
        sides, bottom = told(step(content, "First side:")) + told(step(content, "Corner and second side:")), told(step(content, "Corner and bottom:"))
        self.assertEqual((sides, bottom), ([24, 24], [row]))
        self.assertIn(f"The seam has {sum(sides) + sum(bottom)} sc and 2 corner chains", content)
        self.assertIn("all 8 holes around the pouch, 4 in each panel", content)   # an even number, so the cord ends outside

    def test_the_ball(self):
        content = text("amigurumi-ball")
        stitches, total = 6, 6
        self.assertEqual(told(step(content, "Round 1:")), [6])
        places = {"sc": (1, 1), "inc": (1, 2), "dec": (2, 1)}
        for number in (*range(2, 6), *range(11, 15)):
            line = step(content, f"Round {number}:")
            repeat = re.search(r":\*\* (?:\((.+?)\)|(\w+)) × 6", line)
            work = Work(stitches)
            for _ in range(6):
                for part in (repeat[1] or repeat[2]).lower().split(", "):
                    name, _, times = part.partition(" ")
                    used, made = places[name]
                    for _ in range(int(times or 1)):
                        work.used, work.made = work.used + used, work.made + made
            if number == 11:
                total += 5 * stitches   # Rounds 6 to 10
                self.assertEqual(told(step(content, "Rounds 6–10:")), [stitches])
            stitches = work.end()
            total += stitches
            self.assertIn(f"*({stitches})*", line)
        self.assertEqual(stitches, 6)
        self.assertIn(f"The whole ball has {total} stitches", content)


if __name__ == "__main__":
    unittest.main()
