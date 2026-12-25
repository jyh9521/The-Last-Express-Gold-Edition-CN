// Installing, updating and removing the translation. No window code here, so tests can drive it.
// The backup folder and its journal have the same format as in tools/install.py.
#pragma once
#include <windows.h>
#include <functional>
#include <string>
#include <vector>

struct Item {
    enum Op { Replace, Add, Tail } op;
    std::string path;          // relative to the game, with '/'
    std::string sha256;        // of the finished file
    std::string original;      // of the file it replaces; empty for Add
    unsigned long long size;   // of the finished file
    unsigned long long keep;   // Tail: this many bytes of the original stay
    std::string originalTail;  // Tail: SHA-256 of what follows them in the original
    bool delta;                // the data is a list of copies from the original and new bytes
    size_t at, length;         // place in the unpacked data
    std::string dataSha256;
};

struct Payload {
    std::string version, input;
    std::string cabSha256;
    std::vector<Item> items;
    std::vector<unsigned char> cab;
};

bool readPayload(const std::string& info, std::vector<unsigned char> cab, Payload& out);

enum class State {
    NoGame,       // the folder does not hold the game
    Ready,        // supported original files
    Installed,    // this version is installed
    Partial,      // some files are ours, others are originals, for example after a file check in Steam
    Other,        // another version of the translation, with its backup
    Unsupported,  // a file that is neither original nor ours
};

struct Result { bool ok; std::wstring text; bool needsRights = false; };
using Progress = std::function<void(int percent, const wchar_t* step)>;

State inspect(const std::wstring& game, const Payload& payload, std::wstring* file = nullptr);
std::wstring describe(State state, const std::wstring& file);
Result install(const std::wstring& game, const Payload& payload, const Progress& progress = {});
Result uninstall(const std::wstring& game, const Progress& progress = {});
bool hasBackup(const std::wstring& game);
std::wstring findGame();

// The setting "override high DPI scaling: application" of this user for the game's program.
bool scalingFixed(const std::wstring& game);
bool fixScaling(const std::wstring& game, bool on);
bool noteScaling(const std::wstring& game);  // write into the journal that the installer turned it on

// Tests: end the process at the n-th change to the disk, and use another folder than %LOCALAPPDATA%.
extern int g_stopAt;
extern std::wstring g_userFolder;
