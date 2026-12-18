#include "../runtime/openut_controls.h"
#include <cassert>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <vector>

// Compile the production launch hook against a tiny package-manager fixture.
// No renderer, script VM or installed game is required.
struct Packages {
    std::vector<std::string> maps{"Entry.unr", "CityIntro.unr", "Custom.unr"};
    std::map<std::string, std::string> ini;
    auto GetRootFolderPath() const { return std::filesystem::current_path(); }
    const auto& GetMaps() const { return maps; }
    std::string GetIniValue(const std::string& owner, const std::string& section, const std::string& key) {
        return ini[owner + "." + section + "." + key];
    }
    void SetIniValue(const std::string& owner, const std::string& section,
                     const std::string& key, const std::string& value) {
        ini[owner + "." + section + "." + key] = value;
    }
} packages;
struct Engine { Packages* packages; } instance{&packages};
Engine* engine = &instance;

#include "openut-startup.inc"

int main() {
    std::filesystem::create_directory("Maps");
    for (auto& map : packages.maps)
        std::ofstream("Maps/" + map, std::ios::binary).write("\xc1\x83\x2a\x9e", 4);
    packages.ini["user.DefaultPlayer.Name"] = "Old name";
    Openut_PrepareLaunch("New name");
    assert(packages.ini["user.DefaultPlayer.Name"] == "New name");
    assert(packages.ini["system.URL.LocalMap"] == "CityIntro.unr");
    packages.ini["system.URL.LocalMap"] = "custom.UNR#Gate";
    Openut_PrepareLaunch("New name");
    assert(packages.ini["system.URL.LocalMap"] == "Custom.unr#Gate");
    auto expectError = [](const std::string& error) {
        try { Openut_PrepareLaunch("Uncommitted"); assert(false); }
        catch (const std::runtime_error& e) { assert(std::string(e.what()).find(error) != std::string::npos); }
        assert(packages.ini["user.DefaultPlayer.Name"] == "New name");
    };
    packages.ini["system.URL.EntryMap"] = "Removed";
    expectError("removed.unr");
    packages.ini["system.URL.EntryMap"] = "Entry";
    std::ofstream("Maps/Custom.unr", std::ios::binary).write("test", 4);
    expectError("Invalid Unreal startup package: Maps/Custom.unr");
    std::cout << "Native login identity and persisted startup map validation passed.\n";
}
