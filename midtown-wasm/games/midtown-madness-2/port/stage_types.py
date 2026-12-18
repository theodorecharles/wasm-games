"""Use the supplied registration code without any loader hooks or addresses."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from stage_engine import read_pinned, write

source = read_pinned(Path(sys.argv[1]) / 'src/vehicle/caraudiocontainer.cpp',
                     '09dcb01ebdddc30efe520031ce72d64b6eb7bc93cb744a912cd12eaa18ec051d')
notice = source[:source.index('#include')]
body = source[source.index('void vehCarAudioContainer::RegisterTypes2('):source.index('define_dummy_symbol')]
assert body.count('void vehCarAudioContainer::') == 3
body = body.replace('strtok_s(', 'strtok_r(').replace('_strcmpi(', 'strcasecmp(')
# The old comparator compared ten bytes even for shorter fields. Compare
# through the first terminator and respect the end of the token list.
assert body.count('memcmp(i, "ENDOFDATA", 0xAu)') == 2
body = body.replace('memcmp(i, "ENDOFDATA", 0xAu)', 'i && std::strcmp(i, "ENDOFDATA")')
write(Path(sys.argv[2]), notice + body)
