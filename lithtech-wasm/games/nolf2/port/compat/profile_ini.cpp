// Win32 INI calls used by native profiles and save slots. Files stay in the
// game's writable filesystem; writes replace one complete file atomically.
#include "windows.h"
#include <string>
#include <vector>
#include <fstream>
#include <algorithm>
namespace {
std::string trim(std::string s) {
    size_t a=s.find_first_not_of(" \t\r\n"),b=s.find_last_not_of(" \t\r\n");
    return a==std::string::npos?std::string():s.substr(a,b-a+1);
}
bool equal(const std::string& a,const std::string& b) { return strcasecmp(a.c_str(),b.c_str())==0; }
std::string pathFor(const char* p) {
    std::string s=p?p:"";std::replace(s.begin(),s.end(),'\\','/');return s;
}
bool section(const std::string& line,std::string& name) {
    std::string s=trim(line);if(s.size()<2 || s[0]!='[' || s[s.size()-1]!=']')return false;
    name=trim(s.substr(1,s.size()-2));return true;
}
bool entry(const std::string& line,std::string& key,std::string& value) {
    std::string s=trim(line);if(s.empty() || s[0]==';' || s[0]=='#')return false;
    size_t pos=s.find('=');if(pos==std::string::npos)return false;
    key=trim(s.substr(0,pos));value=trim(s.substr(pos+1));return !key.empty();
}
std::vector<std::string> read(const std::string& path) {
    std::ifstream f(path.c_str());std::vector<std::string> lines;std::string line;
    while(std::getline(f,line)) {if(line.size() && line[line.size()-1]=='\r')line.resize(line.size()-1);lines.push_back(line);}
    return lines;
}
}
extern "C" DWORD GetPrivateProfileStringA(LPCSTR app,LPCSTR key,LPCSTR def,LPSTR out,DWORD size,LPCSTR file) {
    if(!out || !size)return 0;out[0]=0;
    std::vector<std::string> lines=read(pathFor(file)), names;
    std::string current,value=def?def:"", k,v, sec;
    for(size_t i=0;i<lines.size();++i) {
        if(section(lines[i],sec)) {current=sec;if(!app)names.push_back(sec);continue;}
        if(app && equal(current,app) && entry(lines[i],k,v)) {
            if(!key)names.push_back(k);
            else if(equal(k,key)) {value=v;break;}
        }
    }
    if(!app || !key) {
        size_t used=0;if(size<2)return 0;
        for(size_t i=0;i<names.size();++i)for(size_t j=0;j<=names[i].size();++j) {
            if(used>=size-2){out[size-2]=out[size-1]=0;return size-2;}
            out[used++]=j<names[i].size()?names[i][j]:0;
        }
        out[used]=0;if(!used)out[1]=0;return used;
    }
    if(value.size()>1 && ((value[0]=='"' && value[value.size()-1]=='"') || (value[0]=='\'' && value[value.size()-1]=='\'')))value=value.substr(1,value.size()-2);
    size_t n=std::min(value.size(),size_t(size-1));memcpy(out,value.data(),n);out[n]=0;return n;
}
extern "C" BOOL WritePrivateProfileStringA(LPCSTR app,LPCSTR key,LPCSTR value,LPCSTR file) {
    if(!app && !key && !value)return TRUE;
    if(!app || !file || !*file)return FALSE;
    std::string path=pathFor(file),current,sec,k,v;
    std::vector<std::string> lines=read(path),output;
    bool foundSection=false,wrote=false;
    for(size_t i=0;i<lines.size();++i) {
        if(section(lines[i],sec)) {
            if(key && value && equal(current,app) && !wrote){output.push_back(std::string(key)+"="+value);wrote=true;}
            current=sec;if(equal(current,app))foundSection=true;
        }
        if(equal(current,app)) {
            if(!key)continue;
            if(entry(lines[i],k,v) && equal(k,key)) {
                if(value && !wrote){output.push_back(std::string(key)+"="+value);wrote=true;}
                continue;
            }
        }
        output.push_back(lines[i]);
    }
    if(key && value && !wrote) {
        if(!foundSection){if(!output.empty())output.push_back("");output.push_back(std::string("[")+app+"]");}
        output.push_back(std::string(key)+"="+value);
    }
    std::string temp=path+".tmp";FILE* f=fopen(temp.c_str(),"wb");if(!f)return FALSE;
    bool ok=true;for(size_t i=0;i<output.size();++i)if(fwrite(output[i].data(),1,output[i].size(),f)!=output[i].size() || fputc('\n',f)==EOF){ok=false;break;}
    if(fclose(f)!=0)ok=false;
    if(ok && rename(temp.c_str(),path.c_str())==0)return TRUE;
    remove(temp.c_str());return FALSE;
}
