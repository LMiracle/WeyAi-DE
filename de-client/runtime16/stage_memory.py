"""Compatibility entry point. Only verified SDK artifacts are supported."""
import runpy
from pathlib import Path
runpy.run_path(str(Path(__file__).with_name('stage_sdk.py')),run_name='__main__')
