#pragma once
#include <clocale>

namespace ce2 {
// LocalizedStringManager decodes the XML dialogue with mbstowcs. In the
// default C locale musl emits one unpaired surrogate per non-ASCII byte.
// Leave numeric parsing and the rest of the engine's locale unchanged.
inline bool enableUtf8Text() {
    return std::setlocale(LC_CTYPE,"C.UTF-8")!=nullptr;
}
}
