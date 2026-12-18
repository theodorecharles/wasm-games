#include "Precomp.h"
#include "UnrealURL.h"

// Synthetic local travel examples. No engine, game assets, or network.
#include <iostream>

int main() {
    int total = 0, failures = 0;
    auto check = [&](const char* label, bool accepted) {
        ++total;
        failures += !accepted;
        std::cout << (accepted ? "pass " : "FAIL ") << label << '\n';
    };
    const UnrealURL bare("  DM-Arena  ");
    check("strips surrounding whitespace", bare.Map == "DM-Arena");
    const UnrealURL one("DM-Arena?game=Match");
    check("single option", one.GetOption("game") == "Match");
    const UnrealURL two("DM-Arena?game=Match?Difficulty=5");
    check("difficulty following game", two.GetOption("difficulty") == "5");
    const UnrealURL three("DM-Arena?game=Match?Difficulty=5?FragLimit=7");
    check("third option", three.GetOption("FragLimit") == "7");
    const UnrealURL flag("DM-Arena?game=Match?restart");
    check("trailing flag", flag.HasOption("restart"));
    const UnrealURL settings("?load=7?Name=Alice");
    check("option-only travel", settings.Map.empty() && settings.GetOption("name") == "Alice");
    const UnrealURL identity("DM-Arena?Name=Alice");
    check("ClientTravel mixed-case presence", identity.HasOption("Name"));
    check("case-insensitive value", identity.GetOption("nAmE") == "Alice");
    check("no matching prefix", !identity.HasOption("Na"));
    const UnrealURL options("DM-Arena?Difficulty=1?dIfFiCuLtY=4");
    check("replace trailing duplicate", options.GetOption("difficulty") == "4" && options.Options.size() == 1);
    const UnrealURL portal("DM-Arena#Bridge");
    check("retains portal delimiter", portal.ToString() == "DM-Arena#Bridge");
    const UnrealURL before("DM-Arena#Bridge?game=Match");
    check("option after portal", before.GetOption("game") == "Match" && before.Portal == "Bridge");
    const UnrealURL after("DM-Arena?game=Match#Bridge");
    check("portal after option", after.Portal == "Bridge" && after.GetOption("game") == "Match");
    const UnrealURL slash("DM-Arena/Bridge?game=Match?Difficulty=5");
    check("legacy portal through local URL serialization", UnrealURL(slash.ToString()).Portal == "Bridge");
    const UnrealURL base("DM-First?game=Match?Difficulty=2");
    const UnrealURL next(base, UnrealURL("DM-Second?difficulty=1?team=Blue"));
    check("relative travel retains base and new options", next.Map == "DM-Second" &&
          next.GetOption("game") == "Match" && next.GetOption("difficulty") == "1" && next.GetOption("team") == "Blue");
    const UnrealURL replay(three.ToString());
    check("reparse through open/start", replay.GetOptions() == "?game=Match?Difficulty=5?FragLimit=7");
    std::cout << failures << " failed of " << total << '\n';
    return failures != 0;
}
