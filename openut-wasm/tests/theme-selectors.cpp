// Test the actual widget stylesheet parser in isolation. No engine or media.
#include "theme_stylesheet_document.h"
#include "theme_default_stylesheet.h"
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

struct Expected {
    std::uint64_t key;
    ThemeStyleRuleset* rule;
    ThemeStyleSelector* selector;
};

int check(const char* label, const std::string& text, size_t minimum) {
    ThemeStylesheetDocument document(text);
    std::vector<Expected> expected;
    for (size_t i = 0; i < document.rulesets.size(); ++i) {
        auto& rule = document.rulesets[i];
        for (auto& selector : rule.selectors) {
            // Reproduce the existing 64-bit packed order arithmetically.
            // The upper word preserves source order, including after 255 rules.
            const int classes = int(selector.theme.empty()) + int(selector.state.empty());
            const auto key = std::uint64_t(i) * 4294967296ull + classes * 256 + int(selector.widget != "*");
            expected.push_back({key, &rule, &selector});
        }
    }
    std::stable_sort(expected.begin(), expected.end(), [](auto a, auto b) { return a.key < b.key; });
    if (expected.size() < minimum || document.selectors.size() != expected.size()) {
        std::printf("%s unexpected parsed count %zu\n", label, document.selectors.size());
        return 1;
    }
    size_t badKeys = 0, badOrder = 0;
    for (size_t i = 0; i < expected.size(); ++i) {
        const auto& s = document.selectors[i];
        badKeys += s.specificity != expected[i].key;
        badOrder += s.ruleset != expected[i].rule || s.selector != expected[i].selector;
    }
    std::printf("%s selectors %zu, wrong packed keys %zu, wrong order %zu\n",label,
                expected.size(),badKeys,badOrder);
    return badKeys || badOrder;
}
int main() {
    std::printf("word width %zu bits, specificity width %zu bits\n",
        8*sizeof(size_t),8*sizeof(ThemeSortedSelector::specificity));
    int failures = check("default", theme_default_stylesheet, 10);
    failures += check("mixed", "button, button.dark:hover, *, button:hover, button.dark {value:a;}"
         "widget.dark:down {value:b;} button {value:c;}", 7);
    failures += check("ties", "a, b, c, d {value:x;} z, y, w {value:y;}", 7);
    std::string large;
    for (int n=0; n<300; ++n)
        large += n % 2 ? "btn.dark:down {value:y;}" : "btn {value:x;}";
    failures += check("many",large,300);
    return failures;
}
