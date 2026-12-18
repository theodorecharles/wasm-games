// Host-only dependencies for the extracted OpenQ4 functions. All I/O is stdio.
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <strings.h>
#include <vector>
#define ID_INLINE inline
using byte = unsigned char;
#include "definitions.inc"

struct Logger {
  void DPrintf(const char*, ...) {}
  void Printf(const char*, ...) {}
  void Error(const char*, ...) { std::abort(); }
  void FatalError(const char*, ...) { std::abort(); }
  void Warning(const char*, ...) { std::abort(); }
};
Logger logger, *common = &logger;
namespace idLib { Logger *common = &logger; }
struct idStr {
  std::string value;
  operator const char*() const { return value.c_str(); }
  static int Length(const char* s) { return std::strlen(s); }
  int Cmp(const idStr& other) const { return value.compare(other.value); }
};
struct idKeyValue {
  idStr key, value;
  const idStr& GetKey() const { return key; }
  const idStr& GetValue() const { return value; }
};
struct idDict {
  std::vector<idKeyValue> items;
  int GetNumKeyVals() const { return items.size(); }
  const idKeyValue* GetKeyVal(int i) const { return &items.at(i); }
  const idKeyValue* FindKey(const char* k) const {
    for (const auto& kv : items) if (!strcasecmp(kv.key, k)) return &kv;
    return nullptr;
  }
  const char* GetString(const char* k, const char* fallback) const {
    auto* kv = FindKey(k);
    return kv ? kv->value.value.c_str() : fallback;
  }
  void Set(const char* key, const char* value) {
    for (auto& kv : items) if (!strcasecmp(kv.key,key)) {
      kv.value.value = value;
      return;
    }
    items.push_back({{key},{value}});
  }
  void SetInt(const char* key, int n) { Set(key, std::to_string(n).c_str()); }
};
struct idBitMsg {
  byte* writeData;
  const byte* readData;
  int maxSize, curSize, writeBit;
  mutable int readCount, readBit;
  bool allowOverflow, overflowed;
  idBitMsg();
  void Init(byte*,int);
  byte* GetData();
  int GetSize() const;
  int GetMaxSize() const;
  int GetRemainingWriteBits() const;
  int GetNumBitsWritten() const;
  int GetNumBitsRead() const;
  int GetRemainingReadBits() const;
  int ReadBits(int) const;
  int ReadLong() const;
  void BeginWriting();
  void WriteByteAlign();
  void WriteByte(int);
  void WriteShort(int);
  void WriteLong(int);
  void WriteBits(int,int);
  void WriteString(const char*,int=-1);
  void WriteData(const void*,int);
  bool CheckOverflow(int);
  byte* GetByteSpace(int);
  bool WriteDeltaDict(const idDict&,const idDict*);
};
enum { NA_IP, NA_BOT };
struct netadr_t { int type = NA_IP; };
const char* Sys_NetAdrToString(netadr_t) { return "fixture"; }
struct Channel {
  netadr_t address;
  netadr_t GetRemoteAddress() const { return address; }
  int GetMaxOutgoingRate() const { return 16000; }
};
struct serverClient_t {
  serverClientState_t clientState = SCS_FREE;
  Channel channel;
  int clientPing = 48;
};
struct Capture {
  std::vector<byte> bytes;
  void SendPacket(netadr_t,const byte* data,int size) {
    assert(bytes.empty() && size>0 && size<=MAX_MESSAGE_SIZE);
    bytes.assign(data,data+size);
  }
};
struct Files { int GetOSMask() const { return 0x13579bdf; } } files, *fileSystem=&files;
struct Session { struct { idDict serverInfo,userInfo[MAX_ASYNC_CLIENTS]; } mapSpawnData; } sessLocal;
struct CVars {
  const char* match = nullptr;
  const char* GetCVarString(const char* name) const {
    assert(!std::strcmp(name,"browserMatch"));
    return match;
  }
} cvars, *cvarSystem=&cvars;
struct idAsyncServer {
  serverClient_t clients[MAX_ASYNC_CLIENTS];
  Capture serverPort;
  bool active=true;
  bool IsActive() const {return active;}
  void ProcessGetInfoMessage(netadr_t,const idBitMsg&);
};
#include "functions.inc"

int main(int argc,char** argv) {
  assert((argc==3 || argc==4) && sizeof(int)==4);
  cvars.match = argc==4 ? argv[3] : nullptr;
  byte challenge[4];
  assert(std::fread(challenge,1,sizeof(challenge),stdin)==4);
  const std::string roster=argv[1];
  assert(roster.size()<=MAX_ASYNC_CLIENTS);
  idAsyncServer srv;
  srv.active=std::strcmp(argv[2],"inactive")!=0;
  auto& info=sessLocal.mapSpawnData.serverInfo;
  info.Set("si_map","fixture");
  info.Set("si_gameType","DM");
  info.SetInt("si_maxPlayers",std::atoi(argv[2]));
  info.SetInt("net_serverDedicated",1);
  for(size_t i=0;i<roster.size();i++) {
    auto& c=srv.clients[i];
    switch(roster[i]) {
      case 'H': c.clientState=SCS_INGAME;break;
      case 'B': c.clientState=SCS_INGAME;c.channel.address.type=NA_BOT;break;
      case 'C': c.clientState=SCS_CONNECTED;break;
      case 'P': c.clientState=SCS_PUREWAIT;break;
      case 'Z': c.clientState=SCS_ZOMBIE;break;
      case 'F': break;
      default: std::abort();
    }
    sessLocal.mapSpawnData.userInfo[i].Set("ui_name","synthetic");
  }
  idBitMsg request;
  request.Init(challenge,4); request.curSize=4;
  srv.ProcessGetInfoMessage({},request);
  assert(!info.FindKey("browserHumans") && !info.FindKey("browserBots") && !info.FindKey("browserMatch"));
  auto& bytes=srv.serverPort.bytes;
  if (!srv.active) { assert(bytes.empty()); return 0; }
  assert(!bytes.empty());
  return std::fwrite(bytes.data(),1,bytes.size(),stdout)==bytes.size() ? 0 : 1;
}
