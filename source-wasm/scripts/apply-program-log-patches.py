#!/usr/bin/env python3
"""Use program queries for a failed GLSL link, preserving its actual error log."""
import pathlib
import sys

check = '--check' in sys.argv
root = pathlib.Path(next(arg for arg in sys.argv[1:] if arg != '--check'))
file = root / 'togles/linuxwin/cglmprogram.cpp'
before = 'gGL->glGetShaderiv(m_program, GL_INFO_LOG_LENGTH, &maxLength);'
after = 'gGL->glGetProgramiv(m_program, GL_INFO_LOG_LENGTH, &maxLength);'
text = file.read_text()
if text.count(after) == 1 and before not in text:
    pass
elif not check and text.count(before) == 1 and after not in text:
    file.write_text(text.replace(before, after))
else:
    raise SystemExit(f'Unknown program log query context: {file}')
