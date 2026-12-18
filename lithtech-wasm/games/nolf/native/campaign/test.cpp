#include "runtime.h"
#include "credit_cards.h"
#include "credit_raster.h"
#include "localization.h"
#include "missions.h"
#include "cinematic_timeline.h"
#include "actor_routes.h"
#include "movers.h"
#include "intelligence.h"
#include "actor_models.h"
#include "actor_light.h"
#include "preview_renderer.h"
#include "navigation.h"
#include "../lith_rez.h"
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>

using namespace nolf;
#define CHECK(expr)                                                                                          \
    do {                                                                                                     \
        if (!(expr))                                                                                         \
            throw std::runtime_error(std::string(#expr) + " at line " + std::to_string(__LINE__));           \
    } while (false)
static bool has(const std::vector<uint32_t> &values, uint32_t id) {
    return std::find(values.begin(), values.end(), id) != values.end();
}
// Install a known-clear test pose in a throwaway checkpoint without
// editing world, trigger or model records in the archive.
static void atWater(Campaign &campaign, Vec3 eye) {
    // Wait for the authored introductory camera to release movement.
    for (int frame = 0; frame < 700 && !campaign.walk(0, 0); ++frame) {
        for (const auto &line : campaign.currentDialogue())
            CHECK(campaign.dialogueFinished(line.owner, line.choices.empty() ? 0 : 1));
        CHECK(campaign.tick(.2f));
        campaign.drain();
    }
    CHECK(campaign.grounded() && !campaign.cameraActive());
    auto fixture = campaign.save();
    CHECK(fixture.size() > 55 && fixture.substr(0, 5) == "LT2CA");
    fixture[25] = 0;
    fixture[26] = 1;
    std::memcpy(fixture.data() + 27, eye.data(), 12);
    std::memset(fixture.data() + 39, 0, 12);
    uint32_t hash = 2166136261u;
    for (size_t i = 0; i < fixture.size() - 4; ++i)
        hash = (hash ^ uint8_t(fixture[i])) * 16777619u;
    std::memcpy(fixture.data() + fixture.size() - 4, &hash, 4);
    CHECK(campaign.restore(fixture) && campaign.eye() == eye && campaign.swimming());
}
static bool sent(const std::vector<Event> &events, const std::string &target, const std::string &payload) {
    return std::any_of(events.begin(), events.end(), [&](const Event &e) {
        return e.kind == Event::Message && e.target == target && e.payload == payload;
    });
}

static void checkStartupScore(Campaign &campaign, const std::string &world) {
    auto warnings = [&] {
        std::vector<std::string> messages;
        for (auto &event : campaign.drain())
            if (event.kind == Event::Diagnostic && event.target == "Music")
                messages.push_back(event.payload);
        return messages;
    };
    const auto notices = warnings();
    if (world == "WORLDS/T01S03" || world == "WORLDS/T03S01" || world == "WORLDS/M08S02" ||
        world == "WORLDS/M11S02") {
        CHECK(notices.size() == 1 &&
              notices.front().find("MUSIC/URBANSPY/URBANSPY.TXT") != std::string::npos);
        CHECK(!campaign.musicIntensity() && campaign.musicSegment().empty());
    } else if (world == "WORLDS/T10S01") {
        // This world asks for intensity 16 in a control with only 14 levels.
        CHECK(notices.size() == 1 && notices.front().find("music i 16") != std::string::npos);
        CHECK(notices.front().find("MUSIC/NOLFTHEME/NOLFTHEME.TXT") != std::string::npos);
        CHECK(campaign.musicLocked() && campaign.musicIntensity() == 1);
        const auto before = campaign.musicGeneration();
        CHECK(!campaign.send("player", "music i 16"));
        CHECK(campaign.musicGeneration() == before && warnings().empty());
    } else {
        CHECK(notices.empty());
        if (world == "WORLDS/T01S01") {
            CHECK(campaign.musicLocked() && campaign.musicIntensity() == 4);
            CHECK(campaign.musicSegment() == "MUSIC/BADGUY/AMBIENTINTRO1.SGT");
        } else if (world == "WORLDS/M01S01") {
            CHECK(campaign.musicLocked() && campaign.musicIntensity() == 2);
            CHECK(campaign.musicSegment() == "MUSIC/AMBUSH/SILENCE2SUB.SGT");
        } else if (world == "WORLDS/M01S02") {
            // Explicit changes are deliberately ignored while the mood is unlocked.
            CHECK(!campaign.musicLocked() && campaign.musicIntensity() == 1);
            const auto before = campaign.musicGeneration();
            CHECK(campaign.send("player", "music i 999"));
            CHECK(campaign.musicGeneration() == before && warnings().empty());
        }
    }
}

static void creditChecks(LithRez &rez) {
    Localization strings;
    std::string layout;
    CHECK(strings.load(rez) && rez.read_path("ATTRIBUTES/LAYOUT", "TXT", &layout));
    CreditCards roll;
    const auto credits = strings.creditText("CREDITS"), intro = strings.creditText("INTRO");
    CHECK(strings.creditText("UNRELATED").empty());
    CHECK(roll.load(layout, credits, intro));
    CHECK(roll.duration(1) == 200 && roll.count(1) == 41);
    CHECK(roll.duration(2) == 100 && roll.count(2) == 21);
    CHECK(!roll.at(0, 1).card && !roll.at(3, 1).card && !roll.at(2, -1).card &&
          !roll.at(1, std::numeric_limits<float>::quiet_NaN()).card);
    CHECK(!roll.load(layout, ">TIME:bad##>END", ">POS:XY##>END"));
    CHECK(!roll.load(layout, "##>END", "unterminated"));
    CHECK(!roll.load("", credits, intro) && roll.duration(1) == 200);
    CreditRaster text;
    CHECK(text.load(rez, roll.normalFont(), roll.titleFont()));
    unsigned lines = 0, shown = 0, draws = 0;
    std::set<std::string> corners;
    for (unsigned mode : {1u, 2u}) {
        float t = 0;
        for (unsigned index = 1; index <= roll.count(mode); ++index) {
            auto frame = roll.at(mode, t);
            CHECK(frame.card && frame.alpha == 0 && frame.index == index);
            const auto &c = *frame.card;
            CHECK(roll.at(mode, t + .25f).alpha == .5f && roll.at(mode, t + .5f).alpha == 1);
            CHECK(roll.at(mode, t + .75f + c.hold).alpha == .5f);
            CHECK(roll.at(mode, t + 1.f + c.hold).alpha == 0);
            lines += c.lines.size();
            ++shown;
            corners.insert(c.anchor);
            for (int w : {320, 640}) {
                int h = w * 3 / 4;
                std::vector<uint32_t> pixels(w * h, 0xff000000);
                CHECK(text.draw(pixels.data(), w, h, c.lines, c.big, c.x, c.y, c.anchor, 1));
                CHECK(std::any_of(pixels.begin(), pixels.end(), [](uint32_t pixel) { return pixel & 0xffffff; }));
                ++draws;
            }
            t += c.hold + 1.5f;
        }
        CHECK(t == roll.duration(mode) && !roll.at(mode, t).card);
    }
    CHECK(shown == 62 && draws == 124 && lines == 252 && corners.size() == 5);
    std::cout << "Credits, 62 cards, 252 lines, all fade intervals and 124 in-memory draws passed.\n";
}

static void run(const char *path) {
    LithRez rez;
    CHECK(path && rez.open_dir(path));
    creditChecks(rez);
    std::string attributes;
    CHECK(rez.read_path("ATTRIBUTES/MISSIONS", "TXT", &attributes));
    std::string ai;
    CHECK(rez.read_path("ATTRIBUTES/AIBUTES", "TXT", &ai));
    std::vector<Mission> missions;
    CHECK(readMissions(attributes, missions));
    CHECK(missions.size() == 25 && missions[1].levels.size() == 4);
    CHECK(!readMissions("[Mission0]\nLevel1=\"Worlds/bad\"\n", missions));
    CHECK(missions.size() == 25);
    {
        auto text = [](const std::string &name, const std::string &value) {
            uint16_t count = value.size();
            return Property{name, 0, 0, std::string(reinterpret_cast<const char *>(&count), 2) + value};
        };
        auto point = [](const std::string &name, Vec3 v) {
            return Property{name, 1, 0, std::string(reinterpret_cast<const char *>(v.data()), 12)};
        };
        WorldObject receiver{
            "AI_NEUTRAL_TEST",
            {text("Name", "guide"), point("Pos", {0, 0, 64}), point("Dims", {12, 25, 10}),
             text("ActivateOn", "talk mood=happy;msg greeting (on)"),
             text("Initial", "senses 0;unrecognized;preserveactivatecmds;drowsy (pose=chair)")}};
        ActorRoutes actors;
        ActorPose pose;
        CHECK(actors.load({receiver}) && actors.tick(.1f) && actors.pose("guide", pose));
        CHECK(pose.canActivate && pose.seated && pose.drowsy && pose.asleep && !pose.senses);
        auto errors = actors.drain();
        CHECK(errors.size() == 1 && errors[0].kind == Event::Diagnostic &&
              errors[0].payload == "unrecognized");
        CHECK(actors.send("guide", "awake") && actors.pose("guide", pose) && !pose.asleep);
        CHECK(!actors.activate({0, 0, 0}, {0, 0, 1}, 54) && !actors.activate({0, 0, 0}, {1, 0, 0}, 114));
        const auto before = actors.save();
        CHECK(actors.activate({0, 0, 0}, {0, 0, 1}, 55));
        auto first = actors.drain();
        CHECK(first.size() == 2 && first[0].target == "guide" && first[0].payload == "talk mood=happy" &&
              first[1].payload == "msg greeting (on)");
        const auto after = actors.save();
        CHECK(actors.activate({0, 0, 0}, {0, 0, 1}, 55) && actors.drain().empty());
        CHECK(actors.restore(after) && actors.send("guide", "activate") && actors.drain().empty());
        CHECK(actors.restore(before) && actors.send("guide", "activate") && actors.drain().size() == 2);
        CHECK(actors.send("guide", "delcmd activateon") && !actors.activate({0, 0, 0}, {0, 0, 1}, 114));
        CHECK(actors.restore(before) && actors.send("guide", "visible false") &&
              !actors.activate({0, 0, 0}, {0, 0, 1}, 114));
        CHECK(actors.restore(before) && actors.distance({}, {0, 0, 1}, 114) == 54 && actors.save() == before);
        CHECK(actors.send("guide", "solid 0") && actors.pose("guide", pose) && pose.visible &&
              !pose.rayEnabled);
        CHECK(actors.distance({}, {0, 0, 1}, 114) == 114 && !actors.activate({}, {0, 0, 1}, 114));
        const auto noRay = actors.save();
        CHECK(actors.send("guide", "solid 1") && actors.distance({}, {0, 0, 1}, 114) == 54);
        CHECK(actors.restore(noRay) && actors.distance({}, {0, 0, 1}, 114) == 114);
        CHECK(actors.restore(before) && actors.send("guide", "forceground 1"));
        float surface = 0;
        actors.setGroundProbe([&](const Vec3 &, float half) { return surface + half; });
        CHECK(actors.tick(.01f) && actors.pose("guide", pose) && pose.forceGround && pose.position[1] == 25);
        const auto grounded = actors.save();
        CHECK(actors.send("guide", "forceground 0") && actors.restore(grounded));
        surface = 6;
        CHECK(actors.tick(.01f) && actors.pose("guide", pose) && pose.position[1] == 31);
        CHECK(actors.restore(before) && actors.send("guide", "idle pose=chair interrupt=0"));
        CHECK(actors.pose("guide", pose) && !pose.interruptible && !pose.drowsy && pose.seated);
        CHECK(!actors.send("guide", "asleep"));
        auto saved = actors.save();
        CHECK(actors.restore(saved) && actors.pose("guide", pose) && !pose.interruptible);
        CHECK(actors.send("guide", "patrol pts=missingA,missingB") && actors.pose("guide", pose) &&
              !pose.moving);
        errors = actors.drain();
        CHECK(errors.size() == 1 && errors[0].payload == "Patrol idle: insufficient waypoints");
        CHECK(actors.restore(before));
        WorldV66 world;
        world.ok = true;
        auto &wall = world.collision.emplace_back();
        wall = {};
        wall.flags = 1;
        wall.x[0] = -10;
        wall.x[1] = 10;
        wall.y[0] = wall.y[1] = -10;
        wall.y[2] = 10;
        wall.z[0] = wall.z[1] = wall.z[2] = 20;
        Movers movers;
        auto interact = [&](const Vec3 &dir, float reach) { return actors.activate({}, dir, reach); };
        CHECK(!movers.activate({0, 0, 1}, 0, {}, world, interact));
        CHECK(!worldClearTo(world, {}, {0, 0, 1}, 54) && worldClearTo(world, {}, {0, 0, 1}, 19));
        world.collision.clear();
        CHECK(movers.activate({0, 0, 1}, 0, {}, world, interact));
        receiver.properties[3] = text("ActivateOn", "msg other (on)");
        CHECK(actors.load({receiver}) && !actors.restore(before));
        WorldObject routeStart{
            "AINode", {text("Name", "first"), point("Pos", {0, 0, 65}), point("Rotation", {0, 1, 0})}};
        WorldObject routeEnd{"AINode", {text("Name", "last"), point("Pos", {0, 0, 80})}};
        receiver.properties[4] = text("WalkSpeed", "60");
        CHECK(actors.load({receiver, routeStart, routeEnd}));
        const auto startState = actors.save();
        CHECK(actors.send("guide", "patrol pts=first,last face= 1 task= clipboard") && actors.tick(.1f));
        CHECK(actors.pose("guide", pose) && !pose.moving && pose.animation.empty() && pose.yaw == 0);
        const auto waiting = actors.save();
        CHECK(actors.restore(waiting) && actors.save() == waiting && actors.restore(startState));
        CHECK(actors.send("guide", "patrol pts=first,last face=1") && actors.tick(.1f));
        CHECK(actors.pose("guide", pose) && !pose.moving && pose.yaw == 1);
    }
    {
        // The light grid must never cache an initially closed moving door
        // as a static blocker. The exact same fixed wall should block it.
        const Vec3 pos{0, 0, 10}, rgb{100, 80, 60};
        const float radius = 20;
        auto bytes = [](const auto &data) {
            return std::string(reinterpret_cast<const char *>(&data), sizeof(data));
        };
        const WorldObject lamp{"Light",
                               {{"Pos", 1, 0, bytes(pos)},
                                {"LightColor", 1, 0, bytes(rgb)},
                                {"LightRadius", 3, 0, bytes(radius)}}};
        WorldV66 model;
        auto &wall = model.collision.emplace_back();
        wall = {};
        wall.x[0] = -2;
        wall.x[1] = 2;
        wall.y[0] = wall.y[1] = -2;
        wall.y[2] = 2;
        wall.z[0] = wall.z[1] = wall.z[2] = 5;
        wall.flags = 1;
        ActorLight light;
        light.load({lamp});
        CHECK(light.sample(model, {}) == ActorLight::RGB{});
        model.staticCollisionFaces = 0;
        light.load({lamp});
        const ActorLight::RGB clear{50, 40, 30};
        CHECK(light.sample(model, {}) == clear);
        wall.x[2] = 30;
        CHECK(light.sample(model, {}) == clear);
    }
    {
        // A trigger can explicitly forbid skipping. A live lens elsewhere
        // must not convert a dialogue-only trigger into a skippable scene.
        CinematicTimeline timeline;
        WorldObject clip{"CinematicTrigger",
                         {{"StartOn", 5, 0, std::string(1, 1)},
                          {"CreateCamera", 5, 0, std::string(1, 1)},
                          {"CanSkip", 5, 0, std::string(1, 0)}}};
        CHECK(timeline.load(clip) && timeline.active() && !timeline.canSkipCamera());
        CHECK(!timeline.send("SKIP") && timeline.active());
        clip.properties.pop_back();
        CHECK(timeline.load(clip) && timeline.canSkipCamera() && timeline.send("SKIP"));
        CHECK(!timeline.active() && !timeline.canSkipCamera());
        clip.properties.pop_back();
        CHECK(timeline.load(clip) && timeline.active() && !timeline.canSkipCamera());
    }
    {
        // This camera command belongs to the model key at 7400 ms.
        // Loading before or after that crossing must never duplicate it.
        std::string dat;
        std::vector<WorldObject> objects;
        ActorRoutes actors;
        CHECK(rez.read_path("WORLDS/M07S01", "DAT", &dat) && readObjects(dat, objects));
        CHECK(actors.load(objects, ai, [&](const std::string &path, std::string &bytes) {
            return rez.read_path(path.c_str(), "ABC", &bytes);
        }));
        CHECK(actors.send("receptionist", "animate anim=check"));
        for (int i = 0; i < 7; ++i)
            CHECK(actors.tick(1));
        CHECK(actors.tick(.4f));
        const auto message = "msg c1cam1 trigger";
        CHECK(!sent(actors.drain(), "", message));
        const auto before = actors.save();
        CHECK(actors.tick(.002f) && sent(actors.drain(), "", message));
        const auto after = actors.save();
        CHECK(actors.restore(before) && actors.tick(.002f) && sent(actors.drain(), "", message));
        CHECK(actors.save() == after && actors.restore(after) && actors.tick(.5f));
        CHECK(!sent(actors.drain(), "", message));
    }
    std::set<std::string> levels;
    {
        // The fourth positive response changes two branch triggers in the
        // supplied conversation. Returning to a checkpoint must also return
        // both its counter and the trigger lock state.
        std::string dat;
        CHECK(rez.read_path("WORLDS/M13S02", "DAT", &dat));
        Campaign counter;
        CHECK(counter.load(dat, {}, {}, ai, &rez) && counter.bindStaticWorld(dat) && counter.start());
        counter.drain();
        CHECK(counter.send("anger", "inc 3"));
        CHECK(!sent(counter.drain(), "provoked", "unlock"));
        auto before = counter.save();
        CHECK(!before.empty() && counter.send("anger", "inc"));
        auto events = counter.drain();
        CHECK(sent(events, "provoked", "unlock") && sent(events, "failed", "lock"));
        auto after = counter.save();
        CHECK(before != after && counter.restore(before) && counter.send("anger", "inc"));
        CHECK(sent(counter.drain(), "provoked", "unlock") && counter.save() == after);
        CHECK(counter.restore(after) && counter.send("anger", "inc"));
        CHECK(sent(counter.drain(), "reward1", "trigger"));
    }
    unsigned routes = 0, started = 0, total = 0, triggers = 0, exits = 0, grounded = 0, movers = 0,
             swimming = 0;
    size_t actorCount = 0, batchCount = 0, triangles = 0, draws = 0, changed = 0;
    size_t shaded = 0, skippable = 0, protectedCameras = 0;
    size_t records = 0, pages = 0, opened = 0;
    for (const auto &mission : missions)
        for (const auto &world : mission.levels) {
            ++routes;
            levels.insert(world);
            std::string dat;
            if (!rez.read_path(world.c_str(), "DAT", &dat))
                std::cerr << "Missing " << world << "\n";
            Campaign campaign;
            if (!campaign.load(dat, mission.objectives, {}, ai, &rez)) {
                std::cerr << "Could not start " << world << "\n";
                continue;
            }
            CHECK(campaign.bindStaticWorld(dat));
            movers += campaign.moverCount();
            CHECK(campaign.start() && !campaign.start());
            checkStartupScore(campaign, world);
            if (campaign.grounded())
                ++grounded;
            else if (campaign.swimming())
                ++swimming;
            else
                std::cout << "No standing surface at " << world << " spawn\n";
            CHECK(campaign.tick(1.f / 60));
            CHECK(!campaign.tick(std::numeric_limits<float>::infinity()));
            CHECK(!campaign.tick(-.1f));
            auto saved = campaign.save();
            if (saved.empty() || !campaign.restore(saved) || saved != campaign.save())
                throw std::runtime_error("Checkpoint round trip failed on " + world);
            if (world == "WORLDS/M11S02") {
                for (auto name : {"chucka", "chuckb"}) {
                    Vec3 position;
                    CHECK(campaign.actorPosition(name, position) && std::abs(position[1] + 1483.f) < .01f);
                }
            }
            const auto &items = campaign.documents().items();
            records += items.size();
            pages += std::count_if(items.begin(), items.end(), [](const auto &i) { return i.showPopup; });
            // Isolate a visible one-shot document without any follow-up
            // commands. Verify the original parser reaches its exact ID,
            // and that a load neither consumes nor replays the popup.
            if (!items.empty()) {
                std::vector<WorldObject> objects;
                CHECK(readObjects(dat, objects));
                for (const auto item : items) {
                    if (!item.visible || !item.showPopup || item.photoOnly || item.removed)
                        continue;
                    const auto candidates =
                        std::count_if(objects.begin(), objects.end(), [&](const auto &obj) {
                            return obj.type == "Intelligence" && obj.text("Name") == item.name;
                        });
                    if (candidates != 1 || std::any_of(objects.begin(), objects.end(), [&](const auto &obj) {
                            return obj.type == "Intelligence" && obj.text("Name") == item.name &&
                                   !obj.text("PickedUpCommand").empty();
                        }))
                        continue;
                    const auto count = campaign.documents().collected();
                    campaign.drain();
                    CHECK(campaign.send(item.name, "activate") &&
                          campaign.documents().collected() == count + 1);
                    const auto events = campaign.drain();
                    CHECK(std::count_if(events.begin(), events.end(), [&](const auto &e) {
                              return e.kind == Event::Popup && e.amount == item.infoId;
                          }) == 1);
                    const auto collected = campaign.save();
                    CHECK(campaign.restore(collected) && campaign.save() == collected);
                    CHECK(!campaign.send(item.name, "activate") &&
                          campaign.documents().collected() == count + 1);
                    CHECK(campaign.restore(saved) && campaign.save() == saved &&
                          campaign.documents().collected() == count);
                    ++opened;
                    break;
                }
            }
            ActorModels models;
            CHECK(models.load(rez, dat));
            const auto &batches = models.geometry(campaign);
            actorCount += models.actorCount();
            batchCount += batches.size();
            triangles += models.triangleCount();
            for (const auto &batch : batches) {
                CHECK(batch.faces && batch.count && batch.textures && batch.alphaRefs);
                for (size_t i = 0; i < batch.count; ++i) {
                    const auto &face = batch.faces[i];
                    CHECK(!std::memcmp(face.rgb[0], face.rgb[1], 3) &&
                          !std::memcmp(face.rgb[0], face.rgb[2], 3));
                    if (face.rgb[0][0] < 255 || face.rgb[0][1] < 255 || face.rgb[0][2] < 255)
                        ++shaded;
                    CHECK(face.texture < batch.textures->size() &&
                          !(*batch.textures)[face.texture].rgba.empty());
                    for (int j = 0; j < 3; ++j)
                        CHECK(std::isfinite(face.x[j] + face.y[j] + face.z[j] + face.u[j] + face.v[j]));
                }
            }
            // Compare the two in-memory depth passes. No images leave RAM.
            if (!batches.empty()) {
                PreviewRenderer renderer;
                renderer.reset(dat);
                auto capture = [&](const std::vector<V66Geometry> &extra) {
                    CHECK(renderer.draw(rez, campaign.world(), campaign.cameraPosition(), campaign.yaw(),
                                        campaign.pitch(), 320, 240, campaign.roll(), extra));
                    return std::vector<uint32_t>(renderer.pixels(), renderer.pixels() + 320 * 240);
                };
                const auto without = capture({});
                const auto with = capture(batches);
                ++draws;
                changed += without != with;
                const auto expected = batches.size();
                CHECK(models.geometry(campaign).size() == expected);
                CHECK(capture(batches) == with && campaign.save() == saved);
            }
            if (campaign.cameraActive()) {
                const bool allow = campaign.canSkipCamera();
                CHECK(campaign.activate({0, 0, 1}) == allow);
                if (allow) {
                    ++skippable;
                    auto after = campaign.save();
                    CHECK(!after.empty() && after != saved && campaign.restore(saved));
                    CHECK(campaign.canSkipCamera() && campaign.activate({0, 0, 1}) &&
                          campaign.save() == after);
                } else {
                    ++protectedCameras;
                    CHECK(campaign.save() == saved);
                }
            } else
                CHECK(!campaign.canSkipCamera());
            ++started;
        }
    std::cout << "intelligence=" << records << " popup=" << pages << " restored document cases=" << opened
              << std::endl;
    CHECK(records == 370 && pages == 331 && opened > 0);
    std::cout << "actors=" << actorCount << " batches=" << batchCount << " triangles=" << triangles
              << " draws=" << draws << " changed=" << changed << std::endl;
    CHECK(actorCount > 1000 && batchCount > 100 && triangles > 10000 && changed > 0);
    std::cout << "shadedTriangles=" << shaded << " skippable=" << skippable
              << " protectedCameras=" << protectedCameras << std::endl;
    CHECK(shaded > 0 && skippable > 0);
    unsigned maps = 0;
    for (const auto &item : rez.items())
        if (item.type == LithRez::type_from_str("DAT")) {
            std::string dat;
            CHECK(rez.read(&item, &dat));
            std::vector<WorldObject> objects;
            if (!readObjects(dat, objects)) {
                std::cerr << "Cannot parse " << item.path << "\n";
                continue;
            }
            ++maps;
            total += objects.size();
            for (const auto &obj : objects) {
                if (obj.type == "Trigger")
                    ++triggers;
                if (obj.type == "ExitTrigger")
                    ++exits;
            }
            auto count = objects.size();
            std::string truncated = dat.substr(0, 64);
            CHECK(!readObjects(truncated, objects) && objects.size() == count);
        }
    std::cout << "missions=" << missions.size() << " routes=" << routes << " distinct=" << levels.size()
              << " initialized=" << started << " checkpoints=" << started << " grounded=" << grounded
              << " movers=" << movers << " maps=" << maps << " objects=" << total << " triggers=" << triggers
              << " exits=" << exits << " swimming=" << swimming << std::endl;
    const auto &mission = missions[1];
    Campaign one;
    std::string first;
    CHECK(rez.read_path(mission.levels[0].c_str(), "DAT", &first));
    {
        Campaign body;
        CHECK(body.load(first, mission.objectives, {}, ai, &rez) && body.bindStaticWorld(first) &&
              body.start());
        ActorModels models;
        CHECK(models.load(rez, first));
        CHECK(body.send("by0", "animate anim=StDo next=idle"));
        CHECK(body.tick(.375f));
        const auto snapshot = body.save();
        CHECK(!snapshot.empty() && body.actorAnimation("by0") == "StDo");
        auto positions = [&] {
            std::vector<Vec3> points;
            for (const auto &batch : models.geometry(body))
                for (size_t i = 0; i < batch.count; i += 50)
                    points.push_back({batch.faces[i].x[0], batch.faces[i].y[0], batch.faces[i].z[0]});
            return points;
        };
        const auto before = positions();
        CHECK(models.movingCount() > 0 && !before.empty() && body.tick(.2f) && positions() != before);
        CHECK(body.restore(snapshot) && positions() == before);
        CHECK(body.send("by0", "visible 0") && positions().size() < before.size());
        const auto hidden = body.save();
        CHECK(body.send("by0", "visible true") && positions() == before && body.restore(hidden) &&
              body.save() == hidden && positions().size() < before.size());
        models.reset();
        CHECK(!models.actorCount() && !models.modelCount() && !models.triangleCount());
    }
    {
        std::vector<WorldObject> objects;
        CHECK(readObjects(first, objects));
        Navigation graph;
        CHECK(graph.load(objects, first) && graph.size() == 78);
        ActorRoutes actors;
        CHECK(actors.load(objects, ai));
        actors.setPathfinder([](const Vec3 &, const Vec3 &, std::vector<Vec3> &) { return false; });
        Vec3 before, after;
        CHECK(actors.position("by1", before) && graph.contains(before));
        CHECK(actors.send("by1", "goto pts=wait move=walk") && actors.tick(.125f));
        CHECK(actors.position("by1", after) && before == after);
        const auto events = actors.drain();
        CHECK(std::any_of(events.begin(), events.end(), [](const auto &e) {
            return e.kind == Event::Diagnostic && e.target == "by1" &&
                   e.payload == "Unreachable waypoint wait";
        }));
        bool locked = true;
        actors.setDynamicPath(
            [&](const Vec3 &from, const Vec3 &to, std::vector<Vec3> &points, bool &blocked) {
                blocked = locked;
                return !blocked && graph.route(from, to, points);
            });
        CHECK(actors.send("by1", "goto pts=wait move=walk") && actors.tick(.125f));
        CHECK(actors.position("by1", after) && before == after);
        auto waiting = actors.save();
        CHECK(actors.restore(waiting) && actors.save() == waiting);
        locked = false;
        CHECK(actors.tick(.25f) && actors.tick(.125f));
        CHECK(actors.position("by1", after) && before != after);
        before = after;
        locked = true;
        actors.invalidatePaths();
        CHECK(actors.tick(.125f) && actors.position("by1", after) && before == after);
        CHECK(actors.send("by1", "senses 0;visible false;teleport 150,300,120"));
        ActorPose pose;
        CHECK(actors.pose("by1", pose) && !pose.visible && !pose.senses &&
              pose.position == Vec3({150, 300, 120}));
        CHECK(actors.consumeTeleport("by1") && !actors.consumeTeleport("by1"));
        CHECK(!actors.send("by1", "visible 1;teleport MissingPoint") && actors.pose("by1", pose) &&
              !pose.visible);
        auto hidden = actors.save();
        CHECK(actors.send("by1", "remove") && !actors.pose("by1", pose));
        CHECK(actors.restore(hidden) && actors.save() == hidden && actors.pose("by1", pose) && !pose.visible);
        CHECK(actors.send("by1", "visible true;talk pose=chair mood=sad face=player facetime=.1"));
        actors.setPlayerPosition({250, 300, 120});
        actors.setSpeakers({"BY1"});
        CHECK(actors.tick(.25f) && actors.pose("by1", pose) && pose.seated && pose.speaking &&
              pose.mood == "sad" && pose.postureMs == 250 && pose.elapsedMs == 250 &&
              std::abs(pose.yaw - 1.5707963f) < .0001f);
        auto speaking = actors.save();
        actors.setSpeakers({});
        CHECK(actors.tick(.25f) && actors.pose("by1", pose) && !pose.speaking && pose.seated &&
              pose.elapsedMs == 250);
        CHECK(actors.restore(speaking) && actors.save() == speaking && actors.pose("by1", pose) &&
              pose.speaking);
        CHECK(actors.send("by1", "talk mood=agree") && actors.pose("by1", pose) && pose.seated);
        CHECK(actors.send("by1", "talk pose=lean") && actors.pose("by1", pose) && !pose.seated &&
              pose.postureMs == 0);
        CHECK(!actors.send("by1", "talk pose=unknown") && actors.pose("by1", pose) && !pose.seated);
        Event move{Event::Transform, "by1", "", {20, 30, 40}};
        move.rotation = {0, .70710678f, 0, .70710678f};
        CHECK(actors.transform(move) && actors.pose("by1", pose) && pose.position == move.position &&
              std::abs(pose.yaw - 1.5707963f) < .0001f);
        auto count = objects.size();
        uint32_t offset;
        std::memcpy(&offset, first.data() + 4, sizeof(offset));
        std::string invalid = first;
        invalid[offset + 4] = invalid[offset + 5] = 0;
        CHECK(!readObjects(invalid, objects) && objects.size() == count);
        std::memset(invalid.data() + offset, 255, 4);
        CHECK(!readObjects(invalid, objects) && objects.size() == count);
    }
    CHECK(one.load(first, mission.objectives));
    CHECK(one.start());
    Vec3 knob, openedKnob, restoredKnob;
    CHECK(one.moverPosition("DoorKnob2a", knob));
    CHECK(one.send("HingedDoor3", "trigger"));
    CHECK(one.tick(.25f));
    CHECK(one.moverPosition("DoorKnob2a", openedKnob) && openedKnob != knob);
    auto doorSave = one.save();
    CHECK(one.tick(1.f));
    CHECK(one.restore(doorSave));
    CHECK(one.moverPosition("DoorKnob2a", restoredKnob) && restoredKnob == openedKnob);
    CHECK(one.load(first, mission.objectives) && one.start());
    CHECK((one.spawn() == Vec3{1248.f, 320.f, 0.f}));
    auto startup = one.drain();
    CHECK(sent(startup, "player", "music i 2"));
    CHECK(one.objectives() == mission.objectives);
    CHECK(!has(one.objectives(true), 5010));
    CHECK(one.send("trigger3", "lock"));
    one.touch({3248, 64, -512}, {12, 30, 12});
    CHECK(one.tick(.05f));
    CHECK(!has(one.objectives(true), 5010));
    CHECK(one.send("Trigger3", "unlock"));
    one.touch({3248, 64, -512}, {12, 30, 12});
    CHECK(one.tick(.05f));
    CHECK(has(one.objectives(true), 5010));
    CHECK(sent(one.drain(), "HingedDoor3", "triggerclose"));
    auto checkpoint = one.save();
    CHECK(!checkpoint.empty());
    Campaign copy;
    CHECK(copy.load(first, mission.objectives));
    CHECK(copy.restore(checkpoint));
    CHECK(copy.save() == checkpoint);
    auto bad = checkpoint;
    bad[11] ^= 1;
    CHECK(!copy.restore(bad) && copy.save() == checkpoint);
    CHECK(!copy.restore(checkpoint.substr(0, checkpoint.size() - 1)) && copy.save() == checkpoint);
    CHECK(!copy.start());
    for (int i = 0; i < 3; ++i) {
        CHECK(copy.send("casualties", "trigger"));
        CHECK(copy.tick(.01f));
    }
    CHECK(copy.tick(.5f) && !copy.failed());
    CHECK(copy.tick(.5f) && copy.failed());
    CHECK(!copy.send("exit", "trigger") && !copy.exitRequested());
    CHECK(copy.save().empty() && !copy.tick(.05f));
    auto failed = copy.drain();
    CHECK(std::any_of(failed.begin(), failed.end(),
                      [](const Event &e) { return e.kind == Event::MissionFailed && e.amount == 6500; }));
    CHECK(copy.restore(checkpoint) && !copy.failed());
    for (int i = 0; i < 14; ++i)
        CHECK(copy.tick(1.f));
    CHECK(!sent(copy.drain(), "phasetwo", "trigger"));
    CHECK(copy.tick(1.f));
    CHECK(sent(copy.drain(), "phasetwo", "trigger"));
    std::cout
        << "M01S01 startup, contact, lock, objective, delayed failure, rollback and timed command passed.\n";
    Campaign two;
    std::string second;
    CHECK(rez.read_path(mission.levels[1].c_str(), "DAT", &second));
    CHECK(two.load(second, mission.objectives));
    CHECK(!two.restore(checkpoint));
    CHECK(two.start());
    CHECK(two.send("clean2", "trigger"));
    CHECK(two.tick(.01f));
    CHECK(has(two.objectives(), 5005));
    CHECK(two.tick(.5f));
    auto messages = two.drain();
    CHECK(sent(messages, "player", "transmission 5005"));
    CHECK(std::any_of(messages.begin(), messages.end(),
                      [](const Event &e) { return e.kind == Event::Transmission && e.amount == 5005; }));
    // The authored counter requires nine independent notifications.
    for (unsigned i = 0; i < 8; i++) {
        CHECK(two.send("objnew1", "trigger"));
        CHECK(two.tick(.01f));
        CHECK(!has(two.objectives(true), 5005) && !two.exitRequested());
    }
    CHECK(two.send("objnew1", "trigger"));
    CHECK(two.tick(.01f));
    CHECK(two.tick(.01f));
    CHECK(has(two.objectives(true), 5005));
    CHECK(two.exitRequested() && two.fadeSeconds() == 2.f);
    CHECK(two.tick(.75f));
    auto fading = two.save();
    CHECK(two.tick(1.f) && two.fadeRemaining() == .25f);
    CHECK(two.restore(fading) && two.fadeRemaining() == 1.25f);
    CHECK(two.tick(1.f) && two.tick(.25f) && two.fadeRemaining() == 0.f);
    std::cout << "M01S02 authored objective, delayed transmission, exit chain and fade passed.\n";
    CHECK(started == routes && routes == 61 && levels.size() == 61 && maps == 102);
    CHECK(total == 79968 && triggers == 1911 && exits == 68);
    CHECK(grounded + swimming == 61 && swimming > 0);
    std::string sea;
    CHECK(rez.read_path("WORLDS/M06S03", "DAT", &sea));
    Campaign dive;
    CHECK(dive.load(sea, {}, {}, ai) && dive.bindStaticWorld(sea) && dive.start());
    CHECK(dive.swimming() && !dive.grounded() && !dive.swim(0, 4, 0));
    for (int i = 0; i < 475; ++i)
        CHECK(dive.tick(.05f));
    auto waterStart = dive.eye();
    CHECK(dive.swimming() && !dive.walk(10, 0) && dive.swim(0, -15, 0));
    CHECK(std::abs(dive.eye()[1] - waterStart[1] + 15) < .01f);
    auto underwater = dive.save();
    CHECK(dive.swim(0, 128, 0));
    CHECK(dive.eye()[1] > waterStart[1] && dive.eye()[1] + 9 < 384);
    CHECK(dive.restore(underwater) && dive.swimming() && dive.save() == underwater);
    std::cout << "M06S03 underwater camera return, movement, solid ceiling and restore passed.\n";
    CHECK(rez.read_path("WORLDS/M04S02", "DAT", &sea));
    Campaign shore;
    CHECK(shore.load(sea, {}, {}, ai) && shore.bindStaticWorld(sea) && shore.start());
    atWater(shore, {-2749, -1681, -3168});
    CHECK(shore.swim(-6, 0, 0) && shore.grounded() && !shore.swimming());
    CHECK(shore.walk(6, 0) && shore.swimming() && !shore.grounded());
    CHECK(rez.read_path("WORLDS/M10S02", "DAT", &sea));
    Campaign flowing;
    CHECK(flowing.load(sea, {}, {}, ai) && flowing.bindStaticWorld(sea) && flowing.start());
    atWater(flowing, {608, 197, 4448});
    CHECK(flowing.tick(.05f));
    auto current = flowing.save();
    float firstDrop = 197.f - flowing.eye()[1];
    CHECK(firstDrop > 0 && flowing.tick(.05f));
    Vec3 end = flowing.eye();
    CHECK(197.f - end[1] > firstDrop * 2);
    CHECK(flowing.restore(current) && flowing.tick(.05f) && flowing.eye() == end);
    std::cout << "M04S02 reversible shoreline, M10S02 current acceleration and checkpoint passed.\n";
    std::string lift;
    CHECK(rez.read_path("WORLDS/M13S03", "DAT", &lift));
    Campaign ride;
    CHECK(ride.load(lift, {}) && ride.bindStaticWorld(lift) && ride.start());
    Vec3 heavy;
    CHECK(ride.moverPosition("HeavyLift", heavy));
    CHECK(std::abs(ride.eye()[1] - 1895.f) < .05f && std::abs(heavy[1] - 1768.f) < .05f);
    CHECK(ride.send("HeavyLift", "trigger"));
    CHECK(ride.tick(.05f) && ride.eye()[1] == 1895.f);
    for (int i = 0; i < 80; ++i)
        CHECK(ride.tick(.05f));
    CHECK(ride.moverPosition("HeavyLift", heavy));
    CHECK(heavy[1] < 1550 && heavy[1] > 1450 && std::abs(ride.eye()[1] - heavy[1] - 127) < .01f);
    auto halfway = ride.save();
    CHECK(ride.tick(.25f));
    auto continued = ride.eye();
    CHECK(ride.restore(halfway) && ride.tick(.25f) && ride.eye() == continued);
    for (int i = 0; i < 220; ++i)
        CHECK(ride.tick(.05f));
    CHECK(ride.moverPosition("HeavyLift", heavy));
    CHECK(std::abs(ride.eye()[1] - 103.f) < .1f && std::abs(heavy[1] + 24.f) < .1f);
    std::cout << "M13S03 HeavyLift full 1792-unit descent, ride and mid-motion checkpoint passed.\n";
}
int main() {
    try {
        run(std::getenv("WASM_GAME_DATA_ROOT"));
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
