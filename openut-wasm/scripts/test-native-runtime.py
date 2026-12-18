#!/usr/bin/env python3
"""Run the frame limiter and local URL regressions without starting OpenUT."""
import argparse
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('source', type=Path, help='Prepared SurrealEngine source directory')
args = parser.parse_args()
source = args.source.resolve()
engine = source / 'SurrealEngine'
if not (engine / 'UnrealURL.cpp').is_file():
    parser.error('Expected SurrealEngine/UnrealURL.cpp in the prepared source directory')

with tempfile.TemporaryDirectory(prefix='openut-runtime-') as tmp:
    def run_test(name, *extra):
        executable = Path(tmp) / name
        subprocess.run(['c++', '-std=c++20', '-fsanitize=undefined', '-fno-sanitize-recover=all',
                        root / 'tests' / (name + '.cpp'), *extra, '-o', executable], cwd=tmp, check=True)
        subprocess.run([executable], cwd=tmp, check=True)

    run_test('browser-controls')
    run_test('browser-pacing')
    run_test('local-travel', '-I', engine, '-I', source / 'SurrealWidgets/include',
             '-I', source / 'Thirdparty', '-I', source / 'SurrealGPU/include',
             engine / 'UnrealURL.cpp', engine / 'Utils/StrTools.cpp')
    widgets = source / 'SurrealWidgets'
    core = widgets / 'src/core'
    run_test('theme-selectors', '-I', core, '-I', widgets / 'include',
             core / 'theme_stylesheet_document.cpp', core / 'theme_stylesheet_tokenizer.cpp')
