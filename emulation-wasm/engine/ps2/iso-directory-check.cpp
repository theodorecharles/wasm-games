// Read only Play!'s ISO9660 and IOMAN code, never boot an image. Reuse the
// controller, green and Halo Dive diagnostics. No image is written or cloned.
#include "DiskUtils.h"
#include "iop/ioman/OpticalMediaDirectoryIterator.h"
#include <algorithm>
#include <array>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
using Block = ISO9660::CBlockProvider;
constexpr uint32 Sector = Block::BLOCKSIZE;
constexpr uint32 Layer = (3ULL << 30) / Sector;
constexpr uint32 WideCount = ((5ULL << 30) + (256 << 10)) / Sector;
using Bytes = std::array<uint8, Sector>;

void require(bool ok, const char* label) {
    if(!ok) throw std::runtime_error(label);
}
uint32 le32(const uint8* p) {
    return uint32(p[0]) | uint32(p[1]) << 8 | uint32(p[2]) << 16 | uint32(p[3]) << 24;
}
void store(uint8* p, uint32 value, bool both = true) {
    for(unsigned i = 0; i < 4; ++i) {
        p[i] = uint8(value >> (i * 8));
        if(both) p[7-i] = p[i];
    }
}

enum class View { Original, Split, Wide, Short, ClippedName, Oversize, Boundary, Offset16, BrokenLayer, NoRoot, NoLayer };

// Only a sector at a time is read from the original file. A projected root
// directory lives at the end of the original ISO or beyond 5 GiB. One
// complete record moves to its second sector and the original slot is blank.
class Image final : public Framework::CStream {
    std::ifstream file;
    uint64 position = 0;
    uint32 originalCount = 0;
    uint32 originalRoot = 0;
    uint32 pathTable = 0;
    std::map<uint32, Bytes> mapped;
    Bytes sector(uint32 lba) {
        if(count == WideCount && lba >= Layer) lba -= Layer;
        require(lba < originalCount, "only mapped diagnostic sectors may be read");
        Bytes bytes{};
        file.seekg(uint64(lba) * Sector);
        require(bool(file.read(reinterpret_cast<char*>(bytes.data()), bytes.size())), "diagnostic sector read");
        return bytes;
    }
public:
    uint32 count = 0;
    uint32 root = 0;
    uint32 extent = 0;
    uint32 bootSector = 0;
    uint32 bootBytes = 0;
    uint32 reads = 0;
    std::vector<std::string> names;
    std::vector<uint32> seen;
    Image(const char* path, View view) : file(path, std::ios::binary | std::ios::ate) {
        const auto size = file.tellg();
        require(size > 17 * Sector && size < 2 * 1024 * 1024 && size % Sector == 0, "diagnostics only");
        count = originalCount = uint32(size / Sector);
        auto pvd = sector(16);
        require(!std::memcmp(pvd.data()+1, "CD001", 5), "diagnostic ISO");
        pathTable = le32(&pvd[140]);
        auto table = sector(pathTable);
        root = originalRoot = le32(&table[2]);
        auto dir = sector(root);
        extent = le32(&dir[10]);
        require(extent == Sector && root == le32(&pvd[158]), "one original root sector");
        const auto parent = dir[0];
        size_t boot = 0;
        for(size_t at = size_t(parent) + dir[parent]; at < Sector && dir[at]; at += dir[at]) {
            require(at + dir[at] <= Sector && dir[at] >= 34 && dir[at+32] <= dir[at]-33, "diagnostic record");
            names.emplace_back(reinterpret_cast<const char*>(&dir[at+33]), dir[at+32]);
            if(names.back() == "SYSTEM.CNF;1") boot = at;
        }
        require(boot && names.back() == "SYSTEM.CNF;1", "expected diagnostic boot config");
        bootSector = le32(&dir[boot+2]);
        bootBytes = le32(&dir[boot+10]);
        if(view == View::Original) return;
        // Match the existing check-host.mjs wide-disc arrangement. Layer
        // addresses are relative to the beginning of their own filesystem.
        if(view == View::Boundary || view == View::Offset16 || view == View::BrokenLayer || view == View::NoLayer || view == View::NoRoot) {
            count = WideCount;
            store(&pvd[80], Layer + (view == View::Boundary ? 16 : 0));
            mapped[16] = pvd;
            if(view == View::BrokenLayer) {
                auto tail = sector(16);
                store(&tail[140], count, false);
                mapped[Layer+16] = tail;
            }
            if(view == View::NoLayer) mapped[Layer+16] = {};
            if(view == View::NoRoot) mapped[Layer+pathTable] = {};
            return;
        }
        root = view == View::Wide ? (5ULL << 30) / Sector + originalRoot : originalCount;
        count = root + 2;
        extent = 2 * Sector;
        if(view == View::Short) extent = uint32(boot + dir[boot] - 1);
        if(view == View::Oversize) extent = 3 * Sector;
        store(&pvd[80], count);
        store(&pvd[158], root);
        store(&pvd[166], extent);
        store(&table[2], root, false);
        for(size_t at : {size_t(0),size_t(parent)}) {
            store(&dir[at+2], root);
            store(&dir[at+10], extent);
        }
        if(view == View::Split || view == View::Wide) {
            auto& tail = mapped[root+1];
            std::copy_n(dir.begin()+boot, dir[boot], tail.begin());
            std::fill(dir.begin()+boot, dir.end(), 0);
        } else if(view == View::ClippedName) {
            dir[boot] = 34; // The identifier no longer fits the declared record.
        }
        mapped[root] = dir;
        mapped[16] = pvd;
        mapped[pathTable] = table;
    }
    uint64 Read(void* dst, uint64 size) override {
        require((size == Sector || size == 7 || size == 88) && position % Sector == 0 && position + size <= GetLength(), "ISO read bounds");
        require(++reads <= 80, "disc lookup should stay local to requested sectors");
        const auto lba = uint32(position / Sector);
        seen.push_back(lba);
        const auto found = mapped.find(lba);
        const auto bytes = found == mapped.end() ? sector(lba) : found->second;
        std::memcpy(dst, bytes.data(), size);
        position += size;
        return size;
    }
    void Seek(int64 delta, Framework::STREAM_SEEK_DIRECTION whence) override {
        require(whence == Framework::STREAM_SEEK_SET && delta >= 0 && uint64(delta) <= GetLength(), "ISO seek bounds");
        position = uint64(delta);
    }
    uint64 GetLength() override { return uint64(count) * Sector; }
    uint64 Tell() override { return position; }
    bool IsEOF() override { return position == GetLength(); }
    uint64 Write(const void*,uint64) override { throw std::runtime_error("read only"); }
};

void exercise(const char* path, View view, const std::string& action) {
    const auto source = std::make_shared<Image>(path, view);
    auto disc = COpticalMedia::CreateAuto(source);
    auto& iso = *disc->GetFileSystem();
    ISO9660::CDirectoryRecord entry;
    if(action == "layer") {
        const bool dual = view == View::Boundary || view == View::Offset16;
        require(disc->GetDvdIsDualLayer() == dual, "inconsistent layer flag");
        require(disc->GetDvdSecondLayerStart() == (dual ? Layer : 0), "wrong reported layer sector");
        auto* layer = disc->GetFileSystemL1();
        require(bool(layer) == dual, "inconsistent second volume");
        if(dual) {
            require(layer->GetFileRecord(&entry, "SYSTEM.CNF"), "missing second volume file");
            require(entry.GetPosition() == source->bootSector, "wrong layer-relative sector");
            std::unique_ptr<Framework::CStream> cfg(layer->Open("system.cnf;1"));
            require(bool(cfg) && cfg->ReadString(5) == "BOOT2", "wrong second layer bytes");
            require(std::find(source->seen.begin(), source->seen.end(), Layer+source->bootSector) != source->seen.end(),
                    "second layer read redirected to layer zero");
        }
        require(source->reads <= 15, "layer search was not bounded");
    } else if(action == "capacity") {
        ISO9660::CBlockProvider2048 layer(source, Layer);
        require(layer.GetBlockCount() == WideCount - Layer, "second layer spans beyond image");
    } else if(action == "lookup") {
        for(const char* name : {"SYSTEM.CNF;1", "/system.cnf", "\\SYSTEM.CNF"}) {
            require(iso.GetFileRecord(&entry, name), "boot config was hidden");
            require(entry.GetPosition() == source->bootSector && entry.GetDataLength() == source->bootBytes, "boot extent");
        }
        std::unique_ptr<Framework::CStream> cfg(iso.Open("SYSTEM.CNF"));
        require(bool(cfg) && cfg->GetLength() == source->bootBytes, "boot config open");
        require(cfg->ReadString(5) == "BOOT2", "boot config content");
        require(std::count(source->seen.begin(), source->seen.end(), source->root) == 4, "redundant directory read");
        if(view != View::Original)
            require(std::count(source->seen.begin(), source->seen.end(), source->root+1) == 4, "second sector fetch count");
    } else if(action == "enumerate") {
        auto* directory = iso.OpenDirectory("/");
        require(directory != nullptr, "root directory open");
        Iop::Ioman::COpticalMediaDirectoryIterator iter(directory);
        std::vector<std::string> names;
        while(!iter.IsDone()) {
            Iop::Ioman::DIRENTRY item{};
            iter.ReadEntry(&item);
            names.emplace_back(item.name);
            require(item.stat.mode == Iop::Ioman::STAT_MODE_FILE && item.stat.loSize != 0, "IOMAN stat");
            require(names.size() <= source->names.size(), "extra directory entry");
        }
        require(names == source->names, "missing IOMAN entries");
    } else if(action == "prefix") {
        for(const auto* name : {"SYSTEM", "SYSTEM.C", "SYSTEM.CNF;", "SYSTEM.CNF;2", "SYSTEM.CNF;10"})
            require(!iso.GetFileRecord(&entry, name), "partial name matched a different file");
    } else if(action == "bounded") {
        require(!iso.GetFileRecord(&entry, "SYSTEM.CNF"), "read past declared directory record or extent");
        require(std::find(source->seen.begin(), source->seen.end(), source->root+1) == source->seen.end(), "unnecessary sector read");
    } else throw std::runtime_error("unrecognized test");
}
}
// Select the supplied streamed-disc branch in OpticalMedia.cpp without
// linking the VM, a device, or the general-purpose image decoder.
thread_local DiskUtils::ImageStreamFactory DiskUtils::imageStreamFactory =
    [](const fs::path& p) -> std::unique_ptr<Framework::CStream> {
        return std::make_unique<Image>(p.c_str(), View::Original);
    };

int main(int argc, char** argv) {
    if(argc != 2) return 2;
    const struct {View view; const char *label; const char *action;} runs[] = {
        {View::Original,"original","lookup"}, {View::Original,"original","enumerate"},
        {View::Original,"original","prefix"}, {View::Split,"split","lookup"},
        {View::Split,"split","enumerate"}, {View::Wide,"above5GiB","lookup"},
        {View::Wide,"above5GiB","enumerate"}, {View::Short,"short","bounded"},
        {View::ClippedName,"clipped","bounded"}, {View::Oversize,"beyondEnd","bounded"},
        {View::Original,"single","layer"}, {View::Boundary,"boundary","layer"},
        {View::Offset16,"offset16","layer"}, {View::Offset16,"offset16","capacity"},
        {View::NoLayer,"noLayer","layer"}, {View::BrokenLayer,"broken","layer"},
        {View::NoRoot,"missingRoot","layer"}
    };
    int failed = 0;
    for(const auto& run : runs) {
        try {
            exercise(argv[1], run.view, run.action);
            std::cout << "PASS " << run.label << ' ' << run.action << '\n';
        } catch(const std::exception& error) {
            ++failed;
            std::cout << "FAIL " << run.label << ' ' << run.action << ": " << error.what() << '\n';
        }
    }
    return failed ? 1 : 0;
}
