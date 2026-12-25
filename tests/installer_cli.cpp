// Runs one action of the installer without its window, for tests/test_installer.py.
// usage: package_cli install|uninstall|inspect GAME CAB INFO USER_FOLDER [STOP_AT]
#include <cstdio>
#include <fstream>
#include <iterator>
#include "../src/installer/core.h"

static std::vector<unsigned char> read(const wchar_t* path) {
    std::ifstream f(path, std::ios::binary);
    return {std::istreambuf_iterator<char>(f), {}};
}

int wmain(int argc, wchar_t** argv) {
    if (argc < 6) return 2;
    SetConsoleOutputCP(CP_UTF8);
    const std::wstring action = argv[1], game = argv[2];
    const auto info = read(argv[4]);
    Payload payload;
    if (!readPayload(std::string(info.begin(), info.end()), read(argv[3]), payload)) return 3;
    g_userFolder = argv[5];
    g_stopAt = argc > 6 ? _wtoi(argv[6]) : 0;
    std::wstring text;
    int code;
    if (action == L"inspect") {
        std::wstring file;
        const State s = inspect(game, payload, &file);
        text = describe(s, file);
        code = 10 + static_cast<int>(s);
    } else {
        const Result r = action == L"install" ? install(game, payload) : uninstall(game);
        text = r.text;
        code = r.ok ? 0 : 1;
    }
    char out[4096];
    WideCharToMultiByte(CP_UTF8, 0, text.c_str(), -1, out, sizeof out, nullptr, nullptr);
    puts(out);
    return code;
}
