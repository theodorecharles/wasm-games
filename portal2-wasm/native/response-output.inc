// Response objects own their context string. Follow-up metadata belongs to
// the parsed rule, so a value copy retains the same metadata reference.
namespace ResponseRules {
CRR_Response::CRR_Response() : m_szContext(nullptr) {Invalidate();}
CRR_Response::CRR_Response(const CRR_Response &other) : CRR_Response() {*this=other;}
CRR_Response::~CRR_Response() {delete[] m_szContext;}
CRR_Response &CRR_Response::operator=(const CRR_Response &other) {
    if (&other!=this) {
        Init(other.GetType(),other.m_szResponseName,other.m_Params,other.m_szMatchingRule,
             other.m_szContext,other.m_bApplyContextToWorld);
        m_fMatchScore=other.m_fMatchScore;
    }
    return *this;
}
void CRR_Response::SetContext(const char *context) {
    char *owned=nullptr;
    if (context && context[0]) {
        const size_t len=strlen(context)+1;
        owned=new char[len];
        memcpy(owned,context,len);
    }
    delete[] m_szContext;
    m_szContext=owned;
}
void CRR_Response::Invalidate() {
    SetContext(nullptr);
    m_Type=RESPONSE_NONE;
    m_szResponseName[0]=m_szMatchingRule[0]=0;
    m_fMatchScore=0;
    m_bApplyContextToWorld=false;
    m_Params=ResponseParams();
    m_Params.m_pFollowup=nullptr;
}
void CRR_Response::Init(ResponseType_t type,const char *name,const ResponseParams &params,
                        const char *rule,const char *context,bool world) {
    m_Type=type;
    m_Params=params;
    Q_strncpy(m_szResponseName,name?name:"",sizeof(m_szResponseName));
    Q_strncpy(m_szMatchingRule,rule?rule:"",sizeof(m_szMatchingRule));
    SetContext(context);
    m_bApplyContextToWorld=world;
    m_fMatchScore=0;
}
void CRR_Response::GetName(char *buf,size_t n) const {
    if (buf && n) Q_strncpy(buf,m_szMatchingRule,n);
}
void CRR_Response::GetResponse(char *buf,size_t n) const {
    if (buf && n) Q_strncpy(buf,m_szResponseName,n);
}
soundlevel_t CRR_Response::GetSoundLevel() const {
    return m_Params.flags&ResponseParams::RG_SOUNDLEVEL ? soundlevel_t(m_Params.soundlevel) : SNDLVL_TALKING;
}
int CRR_Response::GetOdds() const {
    return m_Params.flags&ResponseParams::RG_ODDS ? m_Params.odds : 100;
}
bool CRR_Response::GetSpeakOnce() const {return (m_Params.flags&ResponseParams::RG_SPEAKONCE)!=0;}
bool CRR_Response::ShouldntUseScene() const {return (m_Params.flags&ResponseParams::RG_DONT_USE_SCENE)!=0;}
bool CRR_Response::ShouldBreakOnNonIdle() const {return (m_Params.flags&ResponseParams::RG_STOP_ON_NONIDLE)!=0;}
float CRR_Response::GetPreDelay() const {
    return m_Params.flags&ResponseParams::RG_DELAYBEFORESPEAK ? m_Params.predelay.Random() : 0;
}
float CRR_Response::GetDelay() const {
    return m_Params.flags&ResponseParams::RG_DELAYAFTERSPEAK ? m_Params.delay.Random() : 0;
}
float CRR_Response::GetRespeakDelay() const {
    return m_Params.flags&ResponseParams::RG_RESPEAKDELAY ? m_Params.respeakdelay.Random() : 0;
}
float CRR_Response::GetWeaponDelay() const {
    return m_Params.flags&ResponseParams::RG_WEAPONDELAY ? m_Params.weapondelay.Random() : 0;
}
const char *CRR_Response::DescribeResponse(ResponseType_t type) {
    static const char *const labels[]={"none","speak","sentence","scene","response","print","entityio"};
    return type>=0 && type<NUM_RESPONSES ? labels[type] : "unknown";
}
void CRR_Response::Describe(const CriteriaSet *criteria) {
    if (criteria) criteria->Describe();
    Msg("%s -> %s %s\n",m_szMatchingRule,DescribeResponse(GetType()),m_szResponseName);
}
} // namespace ResponseRules
