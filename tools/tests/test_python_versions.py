"""What the docs promise about Python (3.8 or newer) that a run of the tests on one newer Python cannot show."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
# the scripts whose command is followed by more words: a request, IDs and reasons, a title, a file, hook names
COMMAND_THEN_WORDS = ["optional/sdd/.github/skills/change/change.py",
                      "optional/sdd/.github/skills/prd-to-release/trace.py",
                      "optional/sdd/.github/skills/adr/adr.py",
                      "optional/sdd/.github/skills/review-change/review.py",
                      "tools/enable_hooks.py"]


class ArgumentsTest(unittest.TestCase):
    def test_an_option_may_come_before_the_words_after_the_command(self):
        # Up to Python 3.11, parse_args refuses `change.py start --new "<the request>"` (unrecognized arguments), the
        # command change.py itself prints; parse_intermixed_args takes it on every version.
        for path in COMMAND_THEN_WORDS:
            text = (ROOT / path).read_text(encoding="utf-8")
            self.assertIn(".parse_intermixed_args(", text, path)
            self.assertNotIn(".parse_args(", text, path)


if __name__ == "__main__":
    unittest.main()
