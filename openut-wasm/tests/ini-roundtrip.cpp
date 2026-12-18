#include "Precomp.h"
#include "Package/IniFile.h"
#include "Utils/File.h"
#include <cstdio>
#include <stdexcept>

int main()
{
    const char* path="/tmp/openut-ini-regression.ini";
    File::write_all_text(path,"; Preserve this comment\n[Test]\nBots[0]=Old\nBots[1]=Keep\nPaths=First\nPaths=Second\nFragLimit=30\n");
    try {
        IniFile config(path);
        config.SetValue("Test","Bots[0]","New");
        config.SetValue("Test","Paths","Changed",1);
        config.SetValue("Test","FragLimit","5");
        config.UpdateFile();
        IniFile saved(path);
        if(saved.GetValue("Test","Bots[0]")!="New" || saved.GetValue("Test","Bots[1]")!="Keep" ||
           saved.GetValue("Test","Paths","",0)!="First" || saved.GetValue("Test","Paths","",1)!="Changed" ||
           saved.GetValue("Test","FragLimit")!="5" || File::read_all_text(path).find("; Preserve this comment")==std::string::npos)
            throw std::runtime_error("INI round-trip changed unrelated values");
        saved.SetValue("Test","FragLimit","10");
        saved.UpdateFile();
        IniFile again(path);
        if(again.GetValue("Test","FragLimit")!="10" || again.GetValue("Test","Paths","",1)!="Changed")
            throw std::runtime_error("Repeated INI update failed");
    } catch(const std::exception& error) { std::fprintf(stderr,"%s\n",error.what()); return 1; }
    std::puts("INI round-trip regression passed");
}
