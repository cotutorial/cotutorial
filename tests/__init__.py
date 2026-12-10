"""Test package marker.

Keeping the suite a real package lets tests import their siblings relatively, so the
result no longer depends on how ``sys.path`` is assembled. Two imports were name-based
and therefore fragile: ``from tests.test_run_receipt import _tutorial`` broke whenever
another top-level ``tests`` package shadowed this one, and ``from test_cotutorial
import FakeTwinerdMcp`` broke under ``--import-mode=importlib``.
"""
