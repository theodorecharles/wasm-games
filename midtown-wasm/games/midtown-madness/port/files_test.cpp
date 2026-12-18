#include "wasm_files.h"

int main()
{
    if (::mkdir("/test", 0700) || ::mkdir("/test/Drive", 0700)) return 1;
    const char* path = "/test/Drive/Fixture.BIN";
    const int fd = ::open(path, O_CREAT | O_EXCL | O_RDWR, 0600);
    if (fd < 0 || ::write(fd, "abc1234XYZ", 10) != 10 || mm1::fileSize(fd) != 10) return 2;
    if (mm1::mountedPath("/TEST\\drive\\FIXTURE.bin") != path) return 3;
    if (mm1::mountedPath("/test/drive/New.sav") != "/test/Drive/New.sav") return 4;
    if (::lseek(fd, 2, SEEK_SET) != 2) return 5;
    char data[5] {};
    if (!mm1::readPage(fd, data, 3, 4, 0, 0) || std::strcmp(data, "1234")) return 6;
    if (::lseek(fd, 0, SEEK_CUR) != 2) return 7;
    if (mm1::readPage(fd, data, 3, 4, 1, 4) || mm1::readPage(fd, data, 3, 4, 5, 0)) return 8;
    if (mm1::readPage(fd, data, 9, 4, 0, 0)) return 9;
    if (::close(fd) != 0) return 10;
    struct { char Path[32]; bool IsDirectory; } info {};
    mm1::Directory parent("/Test");
    if (!parent.next(info) || !info.IsDirectory || std::strcmp(info.Path, "Drive") || parent.next(info)) return 11;
    mm1::Directory folder("/test\\drive");
    if (!folder.next(info) || info.IsDirectory || std::strcmp(info.Path, "Fixture.BIN") || folder.next(info)) return 12;
    return 0;
}
