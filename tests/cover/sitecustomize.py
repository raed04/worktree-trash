"""Python loads this at its start when tests/run.py --coverage has put this folder on the path."""

import coverage

coverage.process_startup()
