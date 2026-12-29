"""A tiny suite the test_watchdog tests run under the watchdog.

Named wdcase_*.py on purpose: the repository's own `unittest discover -s tests`
uses the default test*.py pattern, so these must NOT match it or CI would run the
deliberately slow case directly. The watchdog discovers them with
`--pattern wdcase_*.py`.
"""
import os
import time
import unittest


class SampleTests(unittest.TestCase):
    def test_fast(self):
        self.assertEqual(1 + 1, 2)

    def test_slow(self):
        # Sleeps far past any budget the test sets, so the watchdog must kill it.
        time.sleep(30)

    def test_failing(self):
        # Exits non-zero without timing out: the watchdog reports it as not-passing.
        self.assertEqual(1, 2)

    def test_leaves_child(self):
        # Spawns a long-lived grandchild, then sleeps; killing the group must reap both.
        import subprocess
        import sys
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        time.sleep(30)

    def test_fast_leaves_child(self):
        # Passes immediately but backgrounds a child that INHERITS stdout and outlives the
        # kill timeout. The watchdog must still time this as fast and NOT kill it: a pipe-based
        # wait would block on the child and wrongly report a kill. The child is orphaned (the
        # watchdog only group-kills on an overrun), which mirrors the test's own behaviour.
        import subprocess
        import sys
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"])
        self.assertTrue(True)


if __name__ == "__main__":
    unittest.main()
