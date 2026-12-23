"""
Compatibility shim for legacy 'fba_bench_core.benchmarking' imports.
Redirects to the installed 'benchmarking' package.
"""

import sys

from benchmarking.core import config, engine

# Expose modules that were previously under 'fba_bench_core.benchmarking'
sys.modules["fba_bench_core.benchmarking.engine"] = engine
sys.modules["fba_bench_core.benchmarking.config"] = config

__all__ = ["engine", "config"]
