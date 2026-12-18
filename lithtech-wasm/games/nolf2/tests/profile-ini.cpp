#include "../port/compat/windows.h"
#include <cassert>
#include <string>
#include <fstream>
#include <iostream>
int main() {
    char root[]="/tmp/nolf2-ini-test-XXXXXX";assert(mkdtemp(root));
    std::string file=std::string(root)+"/Save.ini",windows=file;
    for(size_t i=0;i<windows.size();++i)if(windows[i]=='/')windows[i]='\\';
    {std::ofstream f(file.c_str());f<<"; keep this comment\n[Slots]\nSaveGame00=old\n[Other]\nValue=keep\n";}
    assert(WritePrivateProfileStringA("sLoTs","SaveGame00","c01s01",windows.c_str()));
    assert(WritePrivateProfileStringA("Slots","Continue","Quick.sav",windows.c_str()));
    char value[128];assert(GetPrivateProfileStringA("SLOTS","savegame00","",value,sizeof(value),windows.c_str())==6);assert(!strcmp(value,"c01s01"));
    GetPrivateProfileStringA("Other","Value","",value,sizeof(value),file.c_str());assert(!strcmp(value,"keep"));
    GetPrivateProfileStringA("Missing","Value","fallback",value,5,file.c_str());assert(!strcmp(value,"fall"));
    assert(WritePrivateProfileStringA("Slots","SaveGame00",NULL,file.c_str()));
    GetPrivateProfileStringA("Slots","SaveGame00","absent",value,sizeof(value),file.c_str());assert(!strcmp(value,"absent"));
    GetPrivateProfileStringA("Slots",NULL,"",value,sizeof(value),file.c_str());assert(!strcmp(value,"Continue"));assert(value[9]==0);
    assert(WritePrivateProfileStringA("Other",NULL,NULL,file.c_str()));
    GetPrivateProfileStringA("Other","Value","gone",value,sizeof(value),file.c_str());assert(!strcmp(value,"gone"));
    assert(!WritePrivateProfileStringA("Bad","Key","v",(std::string(root)+"/missing/Save.ini").c_str()));
    std::ifstream f(file.c_str());std::string text((std::istreambuf_iterator<char>(f)),std::istreambuf_iterator<char>());assert(text.find("; keep this comment")!=std::string::npos);
    f.close();remove(file.c_str());rmdir(root);
    std::cout<<"Native save INI updates, case-insensitive reads, truncation, deletion and errors passed\n";
}
