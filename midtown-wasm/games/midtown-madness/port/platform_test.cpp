#include "data7/callback.h"
#include "position_files.h"

static int total;
static void increment() { ++total; }

int main()
{
    Callback slots[2];
    CallbackArray functions(slots, 2);
    Callback noArgs = &increment;
    functions.Append(noArgs);
    functions.Append(noArgs);
    functions.Append([](void* ptr) { total += *static_cast<int*>(ptr); });
    int delta = 7;
    functions.Invoke(true, &delta);
    functions.Invoke(false, &delta);
    if (total != 8) return 1;

    char name[8];
    if (arts_strcpy(name, "aBc") || arts_strupr(name) || std::strcmp(name, "ABC")) return 2;
    if (arts_strcpy(name, "overflow") != ERANGE || name[0] != 0) return 3;
    if (arts_sprintf(name, "CULL%02d", 42) != 6 || std::strcmp(name, "CULL42")) return 4;
    if (arts_sprintf(name, "%s", "overflow") != -1 || name[0] != 0) return 5;
    char fields[] = "1,7";
    char* context = nullptr;
    if (std::strcmp(arts_strtok(fields, ",", &context), "1")) return 6;
    if (std::strcmp(arts_strtok(nullptr, ",", &context), "7")) return 7;
    if (arts_strcpy(name, "ab") || arts_strcat(name, "c") || std::strcmp(name, "abc")) return 8;
    if (arts_strcat(name, "defgh") != ERANGE || name[0] != 0) return 9;
    if (mm1::positionIndex("POSI0042.CSV") != 42 || mm1::positionIndex("positions.csv")) return 10;
    if (mm1::positionIndex("posi7x.csv") || mm1::positionIndex("posi2147483647.csv")) return 11;
    if (mm1::positionIndex("posi-1.csv") || mm1::positionIndex("posi8000000000.csv")) return 12;
    if (arts_strncpy(name, "city/road", 4) || std::strcmp(name, "city")) return 13;
    if (arts_strncpy(name, "city/road", 8) != ERANGE || name[0]) return 14;
    if (arts_strncpy(name, "city", 100) || std::strcmp(name, "city")) return 15;
    if (arts_strncpy(name, "city", 0) || name[0]) return 16;
    if (mm1::copy(name, sizeof(name), "city") || std::strcmp(name, "city")) return 17;
    if (mm1::copy(name, 3, "city") != ERANGE || name[0]) return 18;
    return 0;
}
