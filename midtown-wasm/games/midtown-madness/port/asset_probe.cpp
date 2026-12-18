/*
    Open1560 - An Open Source Re-Implementation of Midtown Madness 1 Beta
    Copyright (C) 2020 Brick

    This program is free software: you can redistribute it and/or modify
    it under the terms of the GNU General Public License as published by
    the Free Software Foundation, either version 3 of the License, or
    (at your option) any later version.

    This program is distributed in the hope that it will be useful,
    but WITHOUT ANY WARRANTY; without even the implied warranty of
    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
    GNU General Public License for more details.
*/

#include "stream/vfsystem.h"

#include <algorithm>
#include <bitset>
#include <cmath>
#include <cstddef>
#include <cstring>
#include <limits>
#include <memory>
#include <new>
#include <string>

namespace
{
constexpr usize HeaderSize = sizeof(AresHeader);
constexpr usize NodeSize = sizeof(VirtualFileInode);
constexpr usize RootPreviewLimit = 64;

std::string result;

template <typename T>
bool ReadValue(const u8* bytes, usize size, usize offset, T& value)
{
    if (offset > size || sizeof(T) > size - offset)
        return false;

    std::memcpy(&value, bytes + offset, sizeof(T));
    return true;
}

void AppendJsonString(std::string& output, const std::string& value)
{
    static constexpr char Hex[] = "0123456789abcdef";

    output += '"';
    for (unsigned char c : value)
    {
        switch (c)
        {
            case '"': output += "\\\""; break;
            case '\\': output += "\\\\"; break;
            case '\b': output += "\\b"; break;
            case '\f': output += "\\f"; break;
            case '\n': output += "\\n"; break;
            case '\r': output += "\\r"; break;
            case '\t': output += "\\t"; break;
            default:
                if (c < 0x20)
                {
                    output += "\\u00";
                    output += Hex[c >> 4];
                    output += Hex[c & 0xF];
                }
                else
                {
                    output += static_cast<char>(c);
                }
        }
    }
    output += '"';
}

const char* Fail(const char* message)
{
    result = "{\"valid\":false,\"error\":";
    AppendJsonString(result, message);
    result += '}';
    return result.c_str();
}

bool AddWouldOverflow(usize lhs, usize rhs)
{
    return rhs > std::numeric_limits<usize>::max() - lhs;
}

bool MulWouldOverflow(usize lhs, usize rhs)
{
    return lhs != 0 && rhs > std::numeric_limits<usize>::max() / lhs;
}

bool HasTerminator(const char* names, usize names_size, u32 offset)
{
    return offset < names_size && std::memchr(names + offset, 0, std::min<usize>(256, names_size - offset));
}

// Read the city visibility graph directly from the byte range returned by
// the native VFS. Layout follows asRenderWeb::LoadPortals in mmcity/renderweb.cpp.
struct PortalRecord
{
    u8 flags;
    i8 edgeCount;
    i16 reserved;
    i16 cell1;
    i16 cell2;
    f32 height;
    f32 min[3];
    f32 max[3];
};
static_assert(sizeof(PortalRecord) == 36);

struct PortalSummary
{
    i32 count {};
    i32 extraEdges {};
    std::bitset<32768> cells;

    const char* Read(const u8* bytes, usize size)
    {
        i32 vectors;
        if (!ReadValue(bytes, size, 0, vectors) || vectors != 0 ||
            !ReadValue(bytes, size, 4, count) || count < 0)
            return "Invalid Chicago portal header";
        usize offset = 8;
        for (i32 i = 0; i < count; ++i)
        {
            PortalRecord record;
            if (!ReadValue(bytes, size, offset, record))
                return "Truncated Chicago portal record";
            offset += sizeof(record);
            if (record.edgeCount != 2 && record.edgeCount != 3)
                return "Invalid Chicago portal edge count";
            if (record.cell1 <= 0 || record.cell2 <= 0)
                return "Invalid Chicago portal cell index";
            cells.set(record.cell1);
            cells.set(record.cell2);
            if (!std::isfinite(record.height))
                return "Invalid Chicago portal height";
            for (usize axis = 0; axis < 3; ++axis)
                if (!std::isfinite(record.min[axis]) || !std::isfinite(record.max[axis]))
                    return "Invalid Chicago portal coordinate";
            if (record.edgeCount == 3)
            {
                f32 extra[3];
                if (!ReadValue(bytes, size, offset, extra))
                    return "Truncated Chicago portal extra edge";
                for (f32 value : extra)
                    if (!std::isfinite(value))
                        return "Invalid Chicago portal extra edge coordinate";
                offset += sizeof(extra);
                ++extraEdges;
            }
        }
        return offset == size ? nullptr : "Unexpected trailing Chicago portal data";
    }
};

struct ArchiveCheck
{
    VirtualFileInode* nodes;
    const char* names;
    bool* visited;
    i32 rootCount;
    bool includeIndex;
    usize checked {};
    usize files {};
    std::string preview {};

    // Match the engine's fixed path size. Every recursion consumes at least
    // one name character plus '/', so even a deep tree has bounded depth.
    const char* Walk(u32 first, u32 count, const std::string& prefix)
    {
        for (u32 i = first; i < first + count; ++i)
        {
            if (visited[i])
                return "A directory contains a cycle or a shared child";
            visited[i] = true;

            auto& node = nodes[i];
            char name[256];
            VirtualFileSystem::ExpandName(name, sizeof(name), &node, names);
            if (!*name || std::strpbrk(name, "/\\"))
                return "A node has an invalid path component";
            const std::string path = prefix + name;
            char normalized[128];
            if (path.size() >= sizeof(normalized))
                return "A path exceeds Open1560's lookup buffer";
            VirtualFileSystem::NormalizeName(normalized, sizeof(normalized), path.c_str());
            if (VirtualFileSystem::Lookup(nodes, rootCount, names, normalized) != &node)
                return "Open1560 could not resolve a node by its path";
            ++checked;

            if (node.IsDirectory())
            {
                if (auto error = Walk(node.GetEntryIndex(), node.GetEntryCount(), path + '/'))
                    return error;
            }
            else if (files++ < RootPreviewLimit || includeIndex)
            {
                if (!preview.empty())
                    preview += ',';
                if (includeIndex)
                    preview += "{\"name\":";
                AppendJsonString(preview, path);
                if (includeIndex)
                {
                    preview += ",\"offset\":";
                    preview += std::to_string(node.GetOffset());
                    preview += ",\"size\":";
                    preview += std::to_string(node.GetSize());
                    preview += '}';
                }
            }
        }
        return nullptr;
    }
};
const char* Inspect(const u8* bytes, usize size, usize archive_size, bool include_index)
{
    if (bytes == nullptr)
        return Fail("No archive bytes were supplied");

    AresHeader header {};
    if (!ReadValue(bytes, size, 0, header))
        return Fail("File is smaller than an AngelRes header");

    if (header.Magic != AresMagic)
        return Fail("Magic is not ARES");

    const usize node_count = header.NodeCount;
    if (MulWouldOverflow(node_count, NodeSize))
        return Fail("Node table size overflows address space");

    const usize nodes_size = node_count * NodeSize;
    if (AddWouldOverflow(HeaderSize, nodes_size))
        return Fail("Node table end overflows address space");

    const usize names_offset = HeaderSize + nodes_size;
    const usize names_size = header.NamesSize;
    if (size > archive_size || names_offset > size || names_size > size - names_offset)
        return Fail("Node or name table extends beyond the file");
    if (include_index && node_count > 262144)
        return Fail("Too many nodes for an in-memory file index");

    if (header.RootCount > header.NodeCount)
        return Fail("Root count is larger than node count");

    if (!header.RootCount)
        return Fail("Archive has no roots");

    // The native VFS searches across siblings. Validate every range and
    // string before calling it, including entries after the current node.
    const char* names = reinterpret_cast<const char*>(bytes + names_offset);
    std::unique_ptr<VirtualFileInode[]> nodes(new (std::nothrow) VirtualFileInode[node_count]);
    std::unique_ptr<bool[]> visited(new (std::nothrow) bool[node_count] {});
    if (!nodes || !visited)
        return Fail("Not enough memory for the archive index");
    std::memcpy(nodes.get(), bytes + HeaderSize, nodes_size);
    std::string roots_json;
    roots_json += '[';

    for (usize i = 0; i < node_count; ++i)
    {
        auto& node = nodes[i];
        if (!HasTerminator(names, names_size, node.GetNameOffset()) ||
            (node.GetExtOffset() && !HasTerminator(names, names_size, node.GetExtOffset())))
            return Fail("A node name is outside or unterminated in the name table");

        if (node.IsDirectory())
        {
            const usize first = node.GetEntryIndex();
            const usize count = node.GetEntryCount();
            if (first > node_count || count > node_count - first)
                return Fail("A directory child range is outside the node table");
        }
        else
        {
            const usize offset = node.GetOffset();
            const usize entry_size = node.GetSize();
            if (entry_size == 0x4DCDCD || offset > archive_size || entry_size > archive_size - offset)
                return Fail("A file payload is outside the archive");
            if (entry_size && offset < names_offset + names_size)
                return Fail("A file payload overlaps the archive index");
        }

        if (i < header.RootCount && i < RootPreviewLimit)
        {
            char name[256];
            VirtualFileSystem::ExpandName(name, sizeof(name), &node, names);
            if (i != 0)
                roots_json += ',';
            roots_json += "{\"name\":";
            AppendJsonString(roots_json, name);
            roots_json += ",\"kind\":\"";
            roots_json += node.IsDirectory() ? "directory" : "file";
            roots_json += "\",\"size\":";
            roots_json += std::to_string(node.IsDirectory() ? node.GetEntryCount() : node.GetSize());
            roots_json += '}';
        }
    }

    roots_json += ']';

    ArchiveCheck check {nodes.get(), names, visited.get(), static_cast<i32>(header.RootCount), include_index};
    if (const char* error = check.Walk(0, header.RootCount, {}))
        return Fail(error);
    if (check.checked != node_count)
        return Fail("Archive contains nodes outside the directory tree");
    if (include_index)
    {
        // The caller supplied only the header and tables. Read the actual
        // payloads on demand from the original Blob, never past this buffer.
        result = "{\"valid\":true,\"files\":[";
        result += check.preview;
        result += "]}";
        return result.c_str();
    }

    char city[128];
    VirtualFileSystem::NormalizeName(city, sizeof(city), "/VFS/city/chicago.ptl");
    auto* ptl = VirtualFileSystem::Lookup(nodes.get(), check.rootCount, names, city);
    PortalSummary portals;
    if (ptl)
    {
        if (ptl->IsDirectory())
            return Fail("Expected a Chicago portal file");
        if (const char* error = portals.Read(bytes + ptl->GetOffset(), ptl->GetSize()))
            return Fail(error);
    }

    result = "{\"valid\":true,\"format\":\"AngelRes\",\"archiveBytes\":";
    result += std::to_string(size);
    result += ",\"nodeCount\":";
    result += std::to_string(header.NodeCount);
    result += ",\"resolvedNodes\":";
    result += std::to_string(check.checked);
    result += ",\"fileCount\":";
    result += std::to_string(check.files);
    result += ",\"filePreview\":[";
    result += check.preview;
    result += ']';
    if (ptl)
    {
        result += ",\"chicago\":{\"portals\":";
        result += std::to_string(portals.count);
        result += ",\"extraEdges\":";
        result += std::to_string(portals.extraEdges);
        result += ",\"referencedCells\":";
        result += std::to_string(portals.cells.count());
        result += '}';
    }
    result += ",\"rootCount\":";
    result += std::to_string(header.RootCount);
    result += ",\"namesBytes\":";
    result += std::to_string(header.NamesSize);
    result += ",\"rootsTruncated\":";
    result += header.RootCount > RootPreviewLimit ? "true" : "false";
    result += ",\"roots\":";
    result += roots_json;
    result += '}';
    return result.c_str();
}
} // namespace

extern "C" const char* mm1_probe_archive(const u8* bytes, usize size)
{
    return Inspect(bytes, size, size, false);
}

extern "C" const char* mm1_index_archive(const u8* index, usize index_size, usize archive_size)
{
    return Inspect(index, index_size, archive_size, true);
}
