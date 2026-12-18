#pragma once

#include "stream/filestream.h"
#include "stream/hfsystem.h"
#include "wasm_files.h"
#include <cstdio>
#include <cstdlib>

namespace mm1 {
// The three binary driver records are smaller than the owner's 4096-byte
// stream buffer. Publish an exact flush and successful close together.
class ProfileOutput {
public:
    explicit ProfileOutput(const char* path) : destination_(mountedPath(FQN(path))) {
        if (destination_.empty()) return;
        struct stat st {};
        if (::lstat(destination_.c_str(), &st) == 0 ? !S_ISREG(st.st_mode) : errno != ENOENT)
            return;
        std::string sibling = destination_ + ".pending-XXXXXX";
        const int fd = ::mkstemp(sibling.data());
        if (fd < 0) return;
        pending_.swap(sibling);
        if (::close(fd) == 0 && stream_.Create(pending_.c_str()) == 1)
            open_ = true;
    }
    ProfileOutput(const ProfileOutput&) = delete;
    ProfileOutput& operator=(const ProfileOutput&) = delete;
    ~ProfileOutput() {
        if (open_) stream_.Close();
        if (!pending_.empty()) ::unlink(pending_.c_str());
    }
    explicit operator bool() const { return open_; }
    Stream* get() { return &stream_; }
    Stream* operator->() { return get(); }
    bool commit(isize expected) {
        if (!open_ || expected <= 0 || expected >= 4096) return false;
        const bool complete = stream_.Flush() == expected && stream_.RawSize() == expected;
        open_ = false;
        if (stream_.Close() != 1 || !complete || ::rename(pending_.c_str(), destination_.c_str()) != 0)
            return false;
        pending_.clear();
        return true;
    }
private:
    FileStream stream_ {nullptr, 4096, nullptr};
    std::string destination_, pending_;
    bool open_ = false;
};
}

