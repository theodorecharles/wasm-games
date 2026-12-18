"""In-memory streams for the existing isolated codec and UI tests.

The storage fixture below exercises the real profile_write.h in a temporary
directory and separately injects storage failures at each publication step.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest
if __package__:
    from .test_paths import ENGINE_ROOT, TEST_ROOT
else:
    from test_paths import ENGINE_ROOT, TEST_ROOT

BUFFER_OUTPUT = r"""
namespace mm1 {
struct ProfileOutput {
    Ptr<Stream> writer;
    explicit ProfileOutput(const char* name) : writer(arts_fopen(name,"w")) {}
    explicit operator bool() const {return !!writer;}
    Stream* get() {return writer.get();}
    Stream* operator->() {return get();}
    bool commit(isize expected) {return writer && writer->Flush()==expected;}
};
}
"""


import hashlib
import shutil
import sys

PORT = Path(__file__).resolve().parents[2] / "games/midtown-madness/port"
CODE = ENGINE_ROOT / "code/midtown"


class ProfileWriteTests(unittest.TestCase):
    @unittest.skipUnless(CODE.is_dir() and shutil.which("c++"), "requires pinned 1560 and multilib")
    def test_interrupted_updates_preserve_the_previous_record(self):
        if __package__:
            from . import single
        else:
            import single
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        try:
            from open1560_storage import file_stream
        finally:
            sys.path.pop(0)
        def pinned(name, digest):
            raw = (CODE / name).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            return raw.decode()

        source = pinned("stream/stream.cpp", "5fc662983fd39a4512638494c4ae1b4dbb1680041802acd449445e6baf6dab54")
        disk = file_stream(pinned("stream/filestream.cpp", "63106b70f976bc4f11261ef546434f09870b98da8f9cfb86ba1fb164a4200449"))
        generated = single.generate((CODE / "game.asm").read_text())
        def method(text, name):
            begin = text.index(name)
            return text[begin:text.index("\n}", begin)+2] + "\n"

        # Keep the original Stream::Write/Flush and staged POSIX open, size,
        # write and close. Instrument only the filesystem boundary.
        methods = method(source, "isize Stream::Flush()") + method(source, "isize Stream::Write(")
        methods += disk[disk.index("FileStream::FileStream("):disk.index("void* FileStream::GetMapping()")]
        methods += disk[disk.index("i32 FileStream::RawSeek("):disk.index("i32 FileStream::Stderr()")]
        code = (FIXTURE + methods + '#include "profile_write.h"\n' + RECORDS +
                method(generated, "static bool ProfileSavePath(") +
                generated[generated.index("ulong UpdateCrc("):] + CASES)
        scratch = TEST_ROOT / "profile_io"
        scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as d:
            inc = Path(d)/"stream"
            inc.mkdir()
            # The fixture has declared those types with only the methods used.
            for header in ("filestream.h", "hfsystem.h"):
                (inc/header).write_text("#pragma once\n")
            subprocess.run(["c++", "-m32", "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
                            "-I" + d, "-I" + str(PORT), "-x", "c++", "-", "-o", "save"],
                           input=code, env=dict(os.environ,TMPDIR=d), cwd=d, text=True,
                           check=True, timeout=30)
            subprocess.run(["./save"], check=True, timeout=10, cwd=d)


FIXTURE = r"""
#include "wasm_files.h"
#include <cstdlib>
#include <cstdio>
#include <cassert>
#include <fstream>
#include <iterator>
#include <vector>
using u8=uint8_t; using i8=int8_t; using i32=int; using u32=unsigned;
using isize=std::ptrdiff_t; using usize=std::size_t;
struct FileSystem {};
constexpr int ARTS_STREAM_SUPPORTS_MAPPING=1;
struct Stream {
    u8 local[4096]{}, *buffer_=local;
    isize position_{}, buffer_head_{}, buffer_read_{}, buffer_capacity_{4096};
    int flags_{};
    Stream(void*, isize n, FileSystem*) { assert(n==4096); }
    virtual ~Stream()=default;
    virtual isize RawWrite(const void*,isize)=0;
    virtual i32 RawSeek(i32)=0;
    void Error(const char*) {}
    isize Write(const void*,isize);
    isize Flush();
};
struct FileStream final : Stream {
    int file_handle_, pager_handle_;
    void* file_mapping_{};
    usize mapped_size_{};
    FileStream(void*,isize,FileSystem*);
    ~FileStream() override;
    i32 Close();
    i32 Create(const char*);
    i32 RawSeek(i32) override; i32 RawSize(); i32 RawTell();
    isize RawWrite(const void*,isize) override;
};
const char* FQN(const char* path) { return path; }
enum Failure { none, create_error, write_error, short_write, short_extent, close_error, rename_error };
static Failure fail{};
static int active=-1;
int checkedOpen(const char* p,int flags,int mode) {
    if(fail==create_error){errno=ENOSPC;return -1;}
    return active=::open(p,flags,mode);
}
ssize_t checkedWrite(int fd, const void* p, size_t bytes) {
    assert(fd==active && bytes>0);
    if(fail==write_error){errno=ENOSPC;return -1;}
    if(fail==short_extent){assert(::write(fd,p,bytes-1)==ssize_t(bytes-1));return bytes;}
    return ::write(fd,p,bytes-(fail==short_write));
}
int checkedClose(int fd) {
    const int status=::close(fd);
    if(fd==active) {
        active=-1;
        if (fail==close_error){errno=EIO;return -1;}
    }
    return status;
}
int checkedRename(const char* a,const char* b) {
    assert(active==-1);
    if(fail==rename_error){errno=ENOSPC;return -1;}
    return ::rename(a,b);
}
#define open checkedOpen
#define write checkedWrite
#define close checkedClose
#define rename checkedRename
"""
RECORDS = r"""
#undef open
#undef write
#undef close
#undef rename
struct mmPlayerRecord {
    u8 gap88[0x5c]{};
    u32 ComputeCRC(); i32 SaveBinary(Stream*);
};
struct mmPlayerData {
    char FilePath[128]="players";
    i32 Type=0, LastGamePicked=0, LastRacePicked=0, Progress=0, LastCarColor=0;
    i8 Difficulty=0;
    char PlayerName[40]{}, NetName[40]{}, FileName[40]{}, LastCarPicked[80]{};
    mmPlayerRecord CheckpointRecords[12], CircuitRecords[12], BlitzRecords[12];
    i32 SaveBinary(char*);
    u32 ComputeCRC();
};
"""
CASES = r"""
std::string readFile(const char* name) {
    std::ifstream f(name, std::ios::binary);
    return {std::istreambuf_iterator<char>(f), std::istreambuf_iterator<char>()};
}
void clean() {
    assert(active==-1);
    auto* dir=::opendir("Players");
    assert(dir);
    while(auto* item=::readdir(dir)) assert(!strstr(item->d_name,".pending-"));
    ::closedir(dir);
}
int main() {
    assert(!::mkdir("Players",0700));
    char name[]="player0";
    mmPlayerData player;
    player.Progress=12345;
    assert(player.SaveBinary(name));
    assert(!::rename("Players/player0.sav","Players/PLAYER0.SAV"));
    auto baseline=readFile("Players/PLAYER0.SAV");
    assert(baseline.size()==3693);
    for(int pass=0;pass<4;++pass) {
        player.Progress++;
        for(auto fault:{create_error,write_error,short_write,short_extent,close_error,rename_error}) {
            fail=fault;
            assert(!player.SaveBinary(name));
            assert(readFile("Players/PLAYER0.SAV")==baseline);
            assert(::access("Players/player0.sav", F_OK));
            clean();
        }
        fail=none;
        assert(player.SaveBinary(name));
        auto updated=readFile("Players/PLAYER0.SAV");
        assert(updated.size()==3693 && updated!=baseline);
        baseline=updated;
        clean();
    }
    for (auto length:{248,2127,2326}) {
        const char* file=length==248?"players\\players.dir":"players\\player0.cfg";
        const auto mounted=mm1::mountedPath(file);
        for(auto fault:{none,short_write,close_error,rename_error}) {
            fail=fault;
            std::string contents(length,fail==none?'a':'b');
            {
                mm1::ProfileOutput out(file);
                assert(out && out->Write(contents.data(),length)==length);
                assert(out.commit(length)==(fail==none));
            }
            assert(readFile(mounted.c_str())==std::string(length,'a'));
            clean();
        }
    }
    fail=none;
    assert(!::symlink("PLAYER0.SAV","Players/profile.sav"));
    char alias[]="profile";
    assert(!player.SaveBinary(alias));
    assert(readFile("Players/PLAYER0.SAV")==baseline);
    assert(!::mkdir("Players/other.sav",0700));
    char folder[]="other";
    assert(!player.SaveBinary(folder));
    clean();
}
"""

