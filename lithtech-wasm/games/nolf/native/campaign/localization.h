#pragma once

#include <cstdint>
#include <string>
#include <string_view>
#include <unordered_map>

class LithRez;

namespace nolf {
// Numeric CRES resources paired by the v66 client folders. The focused
// Continue Game control switches both IDs when a game can resume.
namespace menu {
struct Link {
    uint32_t caption;
    uint32_t help;
};

// FolderMain
inline constexpr Link singlePlayer{16, 130};
inline constexpr Link continueGame{102, 208};
inline constexpr Link resume{101, 207};
inline constexpr Link multiplayer{17, 131};
inline constexpr Link options{18, 132};
inline constexpr Link exitGame{20, 133};
inline constexpr uint32_t confirmQuit = 663;

// FolderSingle
inline constexpr uint32_t singleTitle = 2;
inline constexpr Link newGame{21, 134};
inline constexpr Link loadGame{22, 135};
inline constexpr Link saveGame{23, 136};
inline constexpr Link customLevel{24, 137};
inline constexpr Link favorites{469, 138};
inline constexpr Link gallery{636, 637};

// FolderDifficulty
inline constexpr uint32_t difficultyTitle = 3;
inline constexpr Link easy{460, 614};
inline constexpr Link medium{461, 615};
inline constexpr Link hard{462, 616};
inline constexpr Link insane{463, 617};
inline constexpr uint32_t difficultyReminder = 618;

// FolderOptions
inline constexpr uint32_t optionsTitle = 4;
inline constexpr Link display{25, 141};
inline constexpr Link sound{26, 142};
inline constexpr Link controls{468, 143};
inline constexpr Link gameOptions{245, 246};
inline constexpr Link performance{340, 341};

// FolderLoad and FolderSave
inline constexpr uint32_t loadTitle = 6;
inline constexpr uint32_t saveTitle = 7;
inline constexpr Link quickLoad{360, 203};
inline constexpr Link loadCurrent{362, 205};
inline constexpr Link loadSlot{556, 204};
inline constexpr Link quickSave{361, 201};
inline constexpr Link saveSlot{556, 202};
inline constexpr uint32_t emptySlot = 661;
inline constexpr uint32_t sceneNumber = 238;
inline constexpr uint32_t confirmSave = 913;
inline constexpr uint32_t gameSaved = 914;
inline constexpr uint32_t loadFailed = 902;
inline constexpr uint32_t saveFailed = 903;
} // namespace menu

class Localization {
public:
    // Reads the mounted CRES.DLL as data. Failed loads retain the previous table.
    bool load(LithRez &archives);
    // UTF-8, preserving the client's format placeholders. Empty for missing IDs.
    std::string text(uint32_t id) const;
    // UTF-8 TEXT cards with original control lines. Only INTRO and CREDITS.
    std::string creditText(std::string_view name) const;

private:
    std::unordered_map<uint32_t, std::string> strings_;
    std::string intro_, credits_;
};
} // namespace nolf
