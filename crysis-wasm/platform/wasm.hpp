#pragma once
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdarg>

inline int vsprintf_s(char *dst, size_t capacity, const char *format, va_list args) {
    if (!dst || !capacity || !format) return -1;
    int count = vsnprintf(dst, capacity, format, args);
    if (count < 0 || size_t(count) >= capacity) { *dst=0; return -1; }
    return count;
}
inline int sprintf_s(char *dst, size_t capacity, const char *format, ...) {
    va_list args;
    va_start(args, format);
    int count = vsprintf_s(dst, capacity, format, args);
    va_end(args);
    return count;
}
template<size_t N> inline int sprintf_s(char (&dst)[N], const char *format, ...) {
    va_list args;
    va_start(args, format);
    int count = vsprintf_s(dst, N, format, args);
    va_end(args);
    return count;
}

#include <pthread.h>
#ifndef PTHREAD_MUTEX_FAST_NP
#define PTHREAD_MUTEX_FAST_NP PTHREAD_MUTEX_NORMAL
#endif
template<size_t N> inline int vsprintf_s(char (&dst)[N], const char *format, va_list args) {
    return vsprintf_s(dst, N, format, args);
}

#include <cerrno>
#include <malloc.h>
inline int _get_errno(int *result) {
    if (!result) return EINVAL;
    *result=errno;
    return 0;
}

#include <cwchar>
inline int cryWasmFormat(char *dst, size_t n, const char *fmt, va_list args) {
    return vsnprintf(dst,n,fmt,args);
}
inline int cryWasmFormat(wchar_t *dst, size_t n, const wchar_t *fmt, va_list args) {
    return vswprintf(dst,n,fmt,args);
}
