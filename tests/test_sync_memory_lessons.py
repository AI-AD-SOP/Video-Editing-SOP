import unittest

import sync_memory_lessons as sync


class MergeIndex(unittest.TestCase):
    def test_another_editors_lessons_stay_in_the_index(self):
        old = "# Lessons\n- [A](a.md) — old a\n- [B](b.md) — b\n"
        self.assertEqual(sync.merge_index(old, "- [A](a.md) — new a\n"), "- [A](a.md) — new a\n- [B](b.md) — b\n")
        self.assertEqual(sync.merge_index(old, ""), "\n- [A](a.md) — old a\n- [B](b.md) — b\n")


if __name__ == "__main__":
    unittest.main()
