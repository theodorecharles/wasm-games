#pragma once
#include "PS2VM.h"
#include "BasicBlock.h"
#include "Jitter_CodeGen_Wasm.h"
#include "MemoryUtils.h"
#include <emscripten.h>

extern "C" {
uint32 LWL_Proxy(uint32, uint32, CMIPS*);
uint32 LWR_Proxy(uint32, uint32, CMIPS*);
uint64 LDL_Proxy(uint32, uint64, CMIPS*);
uint64 LDR_Proxy(uint32, uint64, CMIPS*);
void SWL_Proxy(uint32, uint32, CMIPS*);
void SWR_Proxy(uint32, uint32, CMIPS*);
void SDL_Proxy(uint32, uint64, CMIPS*);
void SDR_Proxy(uint32, uint64, CMIPS*);
}

class BrowserPlayVM : public CPS2VM {
protected:
    void CreateVM() override {
        // Emscripten reuses workers. Each worker has its own JS import table,
        // which outlives a VM and has room for only one set of guest imports.
        if (!EM_ASM_INT({ return Module['ps2ImportsReady'] ? 1 : 0; })) {
#define PS2_IMPORT(name, signature) Jitter::CWasmFunctionRegistry::RegisterFunction(reinterpret_cast<uintptr_t>(&name), "_" #name, signature);
#include "jit-imports.inc"
#undef PS2_IMPORT
            EM_ASM({ Module['ps2ImportsReady'] = true; });
        }
        CPS2VM::CreateVM();
    }
};
