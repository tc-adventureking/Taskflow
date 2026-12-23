import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from source_edits import expand


class ExpandTests(unittest.TestCase):
    def test_full_source_is_returned_unchanged(self):
        source = "# keep spacing\r\nprint('你好')\n"
        self.assertEqual(expand(source, "ignored"), source)

    def test_edits_use_original_coordinates_and_allow_unordered_adjacent_changes(self):
        original = "abcdef"
        edits = [
            {"find": "ef", "replace": ""},
            {"find": "ab", "replace": "XY"},
            {"find": "cd", "replace": "!"},
        ]
        self.assertEqual(expand(edits, original), "XY!")

    def test_edit_preserves_unicode_and_newlines(self):
        original = "α\r\nbeta\n終"
        edits = [{"find": "beta", "replace": "B\nC"}]
        self.assertEqual(expand(edits, original), "α\r\nB\nC\n終")

    def test_rejects_non_list_or_empty_edit_list(self):
        for value in (None, {}, [], ()):
            with self.subTest(value=value), self.assertRaises(ValueError):
                expand(value, "text")

    def test_rejects_more_than_sixteen_edits(self):
        edits = [{"find": str(i), "replace": "x"} for i in range(17)]
        with self.assertRaises(ValueError):
            expand(edits, "0123456789abcdefgh")

    def test_rejects_invalid_edit_shapes_and_types(self):
        invalid = [
            {"find": "a"},
            {"find": "a", "replace": "b", "extra": 1},
            {"find": "", "replace": "b"},
            {"find": 1, "replace": "b"},
            {"find": "a", "replace": 1},
        ]
        for edit in invalid:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                expand([edit], "a")

    def test_rejects_empty_original_or_non_string_original(self):
        for original in ("", None, 1):
            with self.subTest(original=original), self.assertRaises(ValueError):
                expand([{"find": "a", "replace": "b"}], original)

    def test_rejects_missing_ambiguous_and_overlapping_matches(self):
        cases = [
            ([{"find": "z", "replace": "x"}], "abc"),
            ([{"find": "a", "replace": "x"}], "aba"),
            ([{"find": "aa", "replace": "x"}], "aaa"),
            ([{"find": "ab", "replace": "x"}, {"find": "bc", "replace": "y"}], "abc"),
        ]
        for edits, original in cases:
            with (
                self.subTest(edits=edits, original=original),
                self.assertRaises(ValueError),
            ):
                expand(edits, original)

    def test_rejects_no_change_edits_and_results(self):
        cases = [
            ([{"find": "a", "replace": "a"}], "abc"),
            ([{"find": "a", "replace": "x"}, {"find": "b", "replace": "b"}], "ab"),
            ([{"find": "a", "replace": ""}], "a"),
        ]
        for edits, original in cases:
            with (
                self.subTest(edits=edits, original=original),
                self.assertRaises(ValueError),
            ):
                expand(edits, original)

    def test_rejects_blank_nul_and_oversized_results(self):
        cases = [
            ([{"find": "x", "replace": " \t\n"}], "x"),
            ([{"find": "x", "replace": "\0"}], "x!"),
            ([{"find": "x", "replace": "é" * 128001}], "x!"),
        ]
        for edits, original in cases:
            with (
                self.subTest(replacement_length=len(edits[0]["replace"])),
                self.assertRaises(ValueError),
            ):
                expand(edits, original)

    def test_accepts_exact_256000_utf8_byte_result(self):
        replacement = "é" * 127999 + "a"
        self.assertEqual(len((replacement + "!").encode("utf-8")), 256000)
        self.assertEqual(
            expand([{"find": "x", "replace": replacement}], "x!"), replacement + "!"
        )

    def test_final_size_and_combined_noop(self):
        self.assertEqual(
            expand(
                [{"find": "x", "replace": "a" * 256000}, {"find": "!", "replace": ""}],
                "x!",
            ),
            "a" * 256000,
        )
        with self.assertRaises(ValueError):
            expand([{"find": "x", "replace": "xy"}, {"find": "y", "replace": ""}], "xy")
        self.assertEqual(expand([{"find": "x", "replace": " "}], "x!"), " !")
        with self.assertRaises(ValueError):
            expand([{"find": "x", "replace": "é" * 128000}], "x!")


if __name__ == "__main__":
    unittest.main()
