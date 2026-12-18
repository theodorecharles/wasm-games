#include "../runtime/openut_controls.h"
#include <cassert>
#include <iostream>
#include <limits>
#include <vector>

int main() {
    const std::string prefix(27,'a');
    assert(OpenutPlayerName(prefix+"é")==prefix);
    assert(OpenutPlayerName(std::string(26,'b')+"é!")==std::string(26,'b')+"é");
    assert(OpenutPlayerName("   ?#|\";\n")=="Player");
    assert(OpenutPlayerName("  Lin?Z ")=="Lin Z");
    const std::vector<std::string> maps={"Entry.unr","CityIntro.unr","DM-Deck16][.unr"};
    assert(OpenutLaunchMap("entry",maps)=="Entry.unr");
    assert(OpenutLaunchMap("CITYINTRO.UNR#Gate",maps)=="CityIntro.unr#Gate");
    assert(OpenutLaunchMap("..\\maps\\dm-deck16][",maps)=="DM-Deck16][.unr");
    bool missing=false;
    try { OpenutLaunchMap("Absent",maps); } catch(const std::runtime_error& e) {
        missing=std::string(e.what()).find("absent.unr")!=std::string::npos;
    }
    assert(missing);
    OpenutBindings keys{{"W",""},{"A",""},{"S","Axis aUp Speed=+300.0"},{"D",""},{"X",""},{"Up","MoveForward"}};
    const auto defaults=OpenutMovementDefaults(keys);
    assert(defaults.size()==5 && defaults.at("X")==keys.at("S"));
    assert(defaults.at("W")=="MoveForward" && defaults.at("A")=="StrafeLeft");
    assert(defaults.at("S")=="MoveBackward" && defaults.at("D")=="StrafeRight");
    for(auto key : {"W","A","S","D","X"}) {
        auto custom=keys;
        custom[key]="Jump";
        assert(OpenutMovementDefaults(custom).empty());
    }
    for(const auto& [key,value] : defaults) keys[key]=value;
    assert(OpenutMovementDefaults(keys).empty() && keys.at("Up")=="MoveForward");
    OpenutFrameClock clock;
    for(int display : {60,75,90,120,144,165,240}) {
        for(int target : {30,60,120}) {
            clock.SetTarget(target);
            int frames=0;
            for(int n=0;n<display*10;++n) {
                if(clock.Due(n*1000.0/display)) ++frames;
            }
            assert(std::abs(frames-std::min(target,display)*10)<=1);
            assert(clock.Due(90000));
            assert(!clock.Due(90001)); // no catch-up burst after suspension
        }
    }
    // Alternating dispatch delay at 29.97/59.94/119.88 Hz.
    for (int target : {30, 60, 120}) {
        clock.SetTarget(target);
        int delivered = 0;
        const int ticks = target * 20;
        for (int n = 0; n < ticks; ++n) {
            const double now = n * 1001.0 / target + (n % 2 == 0 ? 1.0 : 0.0);
            delivered += clock.Due(now);
            assert(!clock.Due(now));
        }
        assert(delivered >= ticks - 1);
    }
    clock.SetTarget(-3);
    assert(clock.target==60);
    assert(OpenutAxis(0)==0);
    assert(OpenutAxis(0.01f)==60); // already past the framework deadzone
    assert(OpenutAxis(0.375f)==2250);
    assert(OpenutAxis(-0.5f)==-3000);
    assert(OpenutAxis(-2)==-6000);
    assert(OpenutAxis(1.1f)==6000);
    assert(OpenutAxis(std::numeric_limits<float>::quiet_NaN())==0);
    std::cout << "OpenUT keyboard defaults, analog range and 30/60/120 FPS pacing passed\n";
}
