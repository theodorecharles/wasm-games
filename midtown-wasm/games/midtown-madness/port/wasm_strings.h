#pragma once

#include <cerrno>
#include <cfloat>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <strings.h>

// C++ array overloads used by the engine. Never infer the capacity of a
// raw pointer, and never leave partial resource names on truncation.
namespace mm1 {
inline int copy(char* out, std::size_t capacity, const char* input)
{
    if (!out || !capacity) return EINVAL;
    if (!input || strnlen(input, capacity) == capacity) {
        out[0] = 0;
        return input ? ERANGE : EINVAL;
    }
    std::memmove(out, input, std::strlen(input) + 1);
    return 0;
}

template <std::size_t N>
int copy(char (&out)[N], const char* input)
{
    return copy(out, N, input);
}

template <std::size_t N>
int copyPrefix(char (&out)[N], const char* input, std::size_t count)
{
    const auto length = input ? strnlen(input, count < N ? count : N) : 0;
    if (!input || length == N) {
        out[0] = 0;
        return input ? ERANGE : EINVAL;
    }
    std::memmove(out, input, length);
    out[length] = 0;
    return 0;
}

template <std::size_t N>
int append(char (&out)[N], const char* input)
{
    const auto used = strnlen(out, N);
    if (!input || used == N || strnlen(input, N - used) == N - used) {
        out[0] = 0;
        return input ? ERANGE : EINVAL;
    }
    std::memmove(out + used, input, std::strlen(input) + 1);
    return 0;
}

template <std::size_t N>
int upper(char (&out)[N])
{
    for (auto& c : out) {
        if (!c) return 0;
        if (c >= 'a' && c <= 'z') c = static_cast<char>(c - 'a' + 'A');
    }
    out[0] = 0;
    return EINVAL;
}

template <std::size_t N>
int vformat(char (&out)[N], const char* format, std::va_list args)
{
    const int written = std::vsnprintf(out, N, format, args);
    if (written < 0 || static_cast<std::size_t>(written) >= N) {
        out[0] = 0;
        return -1;
    }
    return written;
}

template <std::size_t N>
int format(char (&out)[N], const char* pattern, ...)
{
    std::va_list args;
    va_start(args, pattern);
    const int written = vformat(out, pattern, args);
    va_end(args);
    return written;
}
} // namespace mm1

#undef arts_strcpy
#undef arts_strncpy
#undef arts_strcat
#undef arts_strupr
#undef arts_vsprintf
#undef arts_sprintf
#undef arts_stricmp
#undef arts_strnicmp
#define arts_strcpy mm1::copy
#define arts_strncpy mm1::copyPrefix
#define arts_strcat mm1::append
#define arts_strupr mm1::upper
#define arts_vsprintf mm1::vformat
#define arts_sprintf mm1::format
#define arts_stricmp strcasecmp
#define arts_strnicmp strncasecmp
#define arts_strtok strtok_r
