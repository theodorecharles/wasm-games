#include <SDL3/SDL_scancode.h>
#include "eventq7/keys.h"
#include "eventq7/sdl_translate.inl"

int main()
{
    struct Mapping {
        SDL_Scancode key;
        i32 virtualKey;
        u8 code;
    };
    const Mapping cases[] = {
        {SDL_SCANCODE_UP, EQ_VK_UP, EQ_KEY_UP},
        {SDL_SCANCODE_DOWN, EQ_VK_DOWN, EQ_KEY_DOWN},
        {SDL_SCANCODE_LEFT, EQ_VK_LEFT, EQ_KEY_LEFT},
        {SDL_SCANCODE_RIGHT, EQ_VK_RIGHT, EQ_KEY_RIGHT},
        {SDL_SCANCODE_SPACE, EQ_VK_SPACE, EQ_KEY_SPACE},
        {SDL_SCANCODE_RETURN, EQ_VK_RETURN, EQ_KEY_RETURN},
        {SDL_SCANCODE_KP_ENTER, EQ_VK_RETURN, EQ_KEY_NUMPADENTER},
        {SDL_SCANCODE_ESCAPE, EQ_VK_ESCAPE, EQ_KEY_ESCAPE},
        {SDL_SCANCODE_W, EQ_VK_W, EQ_KEY_W},
        {SDL_SCANCODE_A, EQ_VK_A, EQ_KEY_A},
        {SDL_SCANCODE_S, EQ_VK_S, EQ_KEY_S},
        {SDL_SCANCODE_D, EQ_VK_D, EQ_KEY_D},
        {SDL_SCANCODE_EQUALS, EQ_VK_OEM_PLUS, EQ_KEY_EQUALS},
        {SDL_SCANCODE_SEMICOLON, EQ_VK_OEM_1, EQ_KEY_SEMICOLON},
        {SDL_SCANCODE_LEFTBRACKET, EQ_VK_OEM_4, EQ_KEY_LBRACKET},
        {SDL_SCANCODE_UNKNOWN, 0, 0},
    };
    for (const auto& test : cases) {
        i32 key = -1;
        u8 code = 255;
        TranslateScancode(test.key, key, code);
        if (key != test.virtualKey || code != test.code) return 1;
    }
    return 0;
}
