"""Use the POSIX filesystem in Emscripten for the supplied engine streams."""

from open1560_startup import exact, section


def handle_types(source):
    source = exact(source, "    void* file_handle_ {};", "    int file_handle_ {-1};")
    return exact(source, "    void* pager_handle_ {};", "    int pager_handle_ {-1};\n    usize mapped_size_ {};")


def file_stream(source):
    source = section(source, '#include "core/minwin.h"', "FileStream::FileStream(",
                     '#include "wasm_files.h"\n\n')
    source = section(source, "    if (file_mapping_ != nullptr)", "    return result;",
                     """    if (file_mapping_)
    {
        ::munmap(file_mapping_, mapped_size_);
        file_mapping_ = nullptr;
        mapped_size_ = 0;
        flags_ &= ~ARTS_STREAM_SUPPORTS_MAPPING;
    }
    if (pager_handle_ >= 0)
    {
        ::close(pager_handle_);
        pager_handle_ = -1;
    }
    if (file_handle_ >= 0)
    {
        result = ::close(file_handle_) == 0 ? 1 : -1;
        file_handle_ = -1;
    }
""")
    source = section(source, "    file_handle_ = CreateFileA(path, GENERIC_READ", "    return (file_handle_",
                     "    file_handle_ = ::open(mm1::mountedPath(path).c_str(), O_RDWR | O_CREAT | O_TRUNC, 0600);\n\n")
    source = exact(source, "reinterpret_cast<usize>(pager_handle_)", "static_cast<usize>(pager_handle_)")
    source = section(source, "    file_handle_ = CreateFileA(path, read_only", "i32 FileStream::Stderr()",
                     """    file_handle_ = ::open(mm1::mountedPath(path).c_str(), read_only ? O_RDONLY : O_RDWR);
    if (file_handle_ < 0)
        return -1;
    if (read_only)
    {
        pager_handle_ = ::dup(file_handle_);
        if (pager_handle_ < 0)
        {
            Close();
            return -1;
        }
        // Mapping is an optional fast path. Fall back to buffered reads
        // if the mounted filesystem cannot supply a private view.
        if (EnableBinaryFileMapping && RawSize() > 0)
        {
            mapped_size_ = RawSize();
            auto* view = ::mmap(nullptr, mapped_size_, PROT_READ | PROT_WRITE, MAP_PRIVATE, pager_handle_, 0);
            if (view != MAP_FAILED)
            {
                file_mapping_ = view;
                flags_ |= ARTS_STREAM_SUPPORTS_MAPPING;
            }
        }
    }
    return 1;
}

isize FileStream::RawRead(void* ptr, isize size)
{
    if (size <= 0) return 0;
    const auto result = ::read(file_handle_, ptr, size);
    return result < 0 ? 0 : result;
}

i32 FileStream::RawSeek(i32 pos)
{
    return static_cast<i32>(::lseek(file_handle_, pos, SEEK_SET));
}

i32 FileStream::RawSize()
{
    return mm1::fileSize(file_handle_);
}

i32 FileStream::RawTell()
{
    return static_cast<i32>(::lseek(file_handle_, 0, SEEK_CUR));
}

isize FileStream::RawWrite(const void* ptr, isize size)
{
    if (size <= 0) return 0;
    const auto result = ::write(file_handle_, ptr, size);
    return result < 0 ? 0 : result;
}

""")
    source = source.replace("CopyIoHandle(", "::dup(").replace("INVALID_HANDLE_VALUE", "-1")
    return section(source, "    DWORD error = GetLastError();", "static mem::cmd_param PARAM_mapping",
                   "    return Stream::GetError(buf, buf_len);\n}\n\n")


def hierarchy(source):
    source = exact(source, '#include "core/minwin.h"', '#include "wasm_files.h"')
    source = exact(source, '    return SetCurrentDirectoryA(path);',
                   "    return ::chdir(mm1::mountedPath(path).c_str()) == 0;")
    source = section(source, "struct HierFileEntry", "Owner<Stream> HierFileSystem::OpenOn(",
                     """FileInfo* HierFileSystem::FirstEntry(const char* path)
{
    if (!QueryOn(path))
        return nullptr;
    Ptr<FileInfo> result = arnew FileInfo();
    Ptr<mm1::Directory> folder = arnew mm1::Directory(FQN(path));
    result->Context = folder.release();
    return NextEntry(result.release());
}

b32 HierFileSystem::GetDir(char* buffer, isize buffer_len)
{
    return buffer && buffer_len > 0 && ::getcwd(buffer, buffer_len);
}

FileInfo* HierFileSystem::NextEntry(FileInfo* info)
{
    auto* folder = static_cast<mm1::Directory*>(info->Context);
    if (folder->next(*info))
        return info;
    delete folder;
    delete info;
    return nullptr;
}

""")
    source = exact(source, "    return GetFileAttributesA(FQN(path)) != INVALID_FILE_ATTRIBUTES;",
                   "    return ::access(mm1::mountedPath(FQN(path)).c_str(), F_OK) == 0;")
    source = source[:source.index("    if (size == 0)\n        size = Size - offset;")]
    return source + """    if (!mm1::readPage(static_cast<int>(Handle), buffer, Offset, Size, offset, size))
        Errorf("PagerInfo_t(%s)::Read - Failed to read 0x%X bytes @ 0x%X: %s", GetPath(), size, offset,
            std::strerror(errno));
}
"""


def archive(source):
    # Refuse truncated archives before allocating an index or following a
    # payload offset. Keep the original node validation and media checks.
    source = exact(source, "    base_stream_->Read(&file_header_, sizeof(file_header_));",
                   """    if (base_stream_->Read(&file_header_, sizeof(file_header_)) != sizeof(file_header_))
        Quitf("Truncated AngelRes header");
    const auto size = base_stream_->Size();
    if (size < 0 || sizeof(AresHeader) + u64(file_header_.NodeCount) * sizeof(VirtualFileInode)
            + file_header_.NamesSize > static_cast<u64>(size))
        Quitf("Truncated AngelRes index");""")
    source = exact(source, "    base_stream_->Read(file_nodes_.get(), file_header_.NodeCount * sizeof(VirtualFileInode));",
                   """    const auto node_bytes = static_cast<isize>(file_header_.NodeCount * sizeof(VirtualFileInode));
    if (node_bytes && base_stream_->Read(file_nodes_.get(), node_bytes) != node_bytes)
        Quitf("Truncated AngelRes nodes");""")
    source = exact(source, "    base_stream_->Read(file_names_.get(), file_header_.NamesSize);",
                   """    const auto names_size = static_cast<isize>(file_header_.NamesSize);
    if (names_size && base_stream_->Read(file_names_.get(), names_size) != names_size)
        Quitf("Truncated AngelRes names");""")
    source = exact(source, "    Ptr<FileInfo> result = arnew FileInfo();",
                   "    if (!node_count) return nullptr;\n    Ptr<FileInfo> result = arnew FileInfo();")
    source = exact(source, "        if (node->IsDirectory())\n        {\n            if (node->GetEntryIndex() +",
                   """        const auto terminated = [this](u32 offset) {
            return std::memchr(file_names_.get() + offset, 0, file_header_.NamesSize - offset) != nullptr;
        };
        if (!terminated(node->GetNameOffset()) || !terminated(node->GetExtOffset()))
            Quitf("Unterminated AngelRes name");
        if (node->IsDirectory())
        {
            if (u64(node->GetEntryIndex()) +""")
    return exact(source, "node->GetOffset() + node->GetSize() > file_size",
                 "u64(node->GetOffset()) + node->GetSize() > file_size")


STORAGE = {
    "stream/vfsystem.cpp": ("0197601da98ff124a5639411b28983508418b5f10f8aa7f2651020c77aeacab0", archive),
    "stream/filestream.h": ("8ee08eca1645616b9559e2575b23b9554cf8c079784b8c8fddfb02fa0b9850c5", handle_types),
    "stream/filestream.cpp": ("63106b70f976bc4f11261ef546434f09870b98da8f9cfb86ba1fb164a4200449", file_stream),
    "stream/hfsystem.cpp": ("56c936323fcd93cac994781a8a0e4e6365c357a0f41646854a24fad9164ef9cf", hierarchy),
}
