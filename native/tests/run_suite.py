"""Run named unittest cases and signal an entirely skipped suite to CTest."""

import os
import sys
import unittest


class SuiteResult(unittest.TextTestResult):
    current = None
    skipped_cases = 0

    def startTest(self, test):
        self.current = test
        super().startTest(test)

    def addSkip(self, test, reason):
        # Subtest and class fixture skips do not correspond to a started case.
        if test is self.current:
            self.skipped_cases += 1
        super().addSkip(test, reason)


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:])
    result = unittest.TextTestRunner(resultclass=SuiteResult).run(suite)
    if not result.wasSuccessful():
        sys.exit(1)
    if result.skipped and result.skipped_cases == result.testsRun:
        sys.exit(77)
