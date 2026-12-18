#pragma once

#include <algorithm>
#include <cerrno>
#include <climits>
#include <cstdint>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <string>
#include <strings.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace mm1 {
// Windows paths in the supplied media and engine use mixed separators
// and case. Prefer exact matches, then emulate ASCII case folding for
// existing components. A new save name keeps its original spelling.
inline std::string mountedPath(const char* source)
{
    if (!source || !*source) return {};
    std::string requested(source);
    std::replace(requested.begin(), requested.end(), '\\', '/');
    if (::access(requested.c_str(), F_OK) == 0) return requested;
    std::string resolved = requested.front() == '/' ? "/" : ".";
    for (std::size_t start = 0; start < requested.size();) {
        const auto end = requested.find('/', start);
        std::string part = requested.substr(start, end - start);
        start = end == std::string::npos ? requested.size() : end + 1;
        if (part.empty() || part == ".") continue;
        const auto prefix = resolved == "/" ? resolved : resolved + "/";
        if (::access((prefix + part).c_str(), F_OK) != 0) {
            if (auto* folder = ::opendir(resolved.c_str())) {
                while (auto* entry = ::readdir(folder)) {
                    if (strcasecmp(entry->d_name, part.c_str()) == 0) {
                        part = entry->d_name;
                        break;
                    }
                }
                ::closedir(folder);
            }
        }
        resolved = prefix + part;
    }
    return resolved;
}

inline int fileSize(int descriptor)
{
    struct stat status {};
    if (::fstat(descriptor, &status) || status.st_size < 0) return -1;
    if (status.st_size > INT_MAX) {
        errno = EOVERFLOW;
        return -1;
    }
    return static_cast<int>(status.st_size);
}

inline bool readPage(int descriptor, void* bytes, std::uint32_t base,
                     std::uint32_t length, std::uint32_t offset, std::uint32_t count)
{
    if (offset > length || count > length - offset) {
        errno = EINVAL;
        return false;
    }
    if (!count) count = length - offset;
    if (!count) return true;
    if (!bytes) {
        errno = EINVAL;
        return false;
    }
    const off_t begin = static_cast<off_t>(base) + offset;
    std::size_t read = 0;
    while (read < count) {
        const auto result = ::pread(descriptor, static_cast<char*>(bytes) + read,
                                    count - read, begin + read);
        if (result < 0 && errno == EINTR) continue;
        if (result < 0) return false;
        if (!result) {
            errno = EIO;
            return false;
        }
        read += result;
    }
    return true;
}

struct Directory {
    std::string path;
    DIR* handle;
    explicit Directory(const char* name)
        : path(mountedPath(name)), handle(::opendir(path.c_str())) {}
    Directory(const Directory&) = delete;
    Directory& operator=(const Directory&) = delete;
    ~Directory() { if (handle) ::closedir(handle); }

    template <typename Info> bool next(Info& info)
    {
        if (!handle) return false;
        while (auto* entry = ::readdir(handle)) {
            const char* name = entry->d_name;
            if (!std::strcmp(name, ".") || !std::strcmp(name, "..")) continue;
            const auto length = std::strlen(name);
            if (length >= sizeof(info.Path)) continue;
            struct stat status {};
            if (::stat((path + "/" + name).c_str(), &status)) continue;
            std::memcpy(info.Path, name, length + 1);
            info.IsDirectory = S_ISDIR(status.st_mode);
            return true;
        }
        return false;
    }
};
}
