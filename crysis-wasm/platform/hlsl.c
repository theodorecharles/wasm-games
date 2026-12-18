// Isolate the shader library's C headers from the game's Win32 SDK.
#include <stdlib.h>
#include <string.h>
#include <vkd3d_shader.h>

int ce_compile(const char *text, size_t len, const char *entry, const char *profile,
               void **bytes, size_t *length, char **diagnostics)
{
    struct vkd3d_shader_hlsl_source_info src = {
        .type = VKD3D_SHADER_STRUCTURE_TYPE_HLSL_SOURCE_INFO,
        .entry_point = entry, .profile = profile
    };
    struct vkd3d_shader_compile_info ci = {
        .type = VKD3D_SHADER_STRUCTURE_TYPE_COMPILE_INFO,
        .next = &src, .source = {text, len},
        .source_type = VKD3D_SHADER_SOURCE_HLSL,
        .target_type = VKD3D_SHADER_TARGET_D3D_BYTECODE,
        .log_level = VKD3D_SHADER_LOG_WARNING
    };
    struct vkd3d_shader_code output = {0};
    char *messages = NULL;
    int status = vkd3d_shader_compile(&ci, &output, &messages);
    *diagnostics = messages ? strdup(messages) : NULL;
    vkd3d_shader_free_messages(messages);
    *length = 0;
    *bytes = NULL;
    if (status >= 0 && output.size) {
        *bytes = malloc(output.size);
        if (*bytes) {
            *length = output.size;
            memcpy(*bytes, output.code, output.size);
        }
    }
    vkd3d_shader_free_shader_code(&output);
    return *length ? 0 : -1;
}
