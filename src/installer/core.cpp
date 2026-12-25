#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bcrypt.h>
#include <setupapi.h>
#include <tlhelp32.h>
#include <algorithm>
#include <map>
#include "core.h"

using std::string;
using std::wstring;
typedef unsigned long long u64;
typedef std::vector<unsigned char> Bytes;

int g_stopAt = 0;
wstring g_userFolder;

namespace {

const wchar_t kExe[] = L"TheLastExpressSteam.exe";
const wchar_t kBackup[] = L"\\_tle_zh_cn_backup";
const wchar_t kJournal[] = L"\\journal.json";
const wchar_t kTail[] = L".tle-orig-tail";
const wchar_t kNew[] = L".tle-zh-tmp";
const char kBio[] = "res/xml/bio_en.xml";
const wchar_t kLayers[] = L"Software\\Microsoft\\Windows NT\\CurrentVersion\\AppCompatFlags\\Layers";
const wchar_t kFlag[] = L"HIGHDPIAWARE";

// Called before every change to the disk.
void step() { if (g_stopAt && !--g_stopAt) ExitProcess(99); }

wstring wide(const string& s) {
    const int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    wstring w(n, 0);
    if (n) MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), &w[0], n);
    return w;
}

wstring local(const string& rel) {
    wstring w = L"\\" + wide(rel);
    std::replace(w.begin(), w.end(), L'/', L'\\');
    return w;
}

// Paths come from the package or from the journal, which anybody can edit.
bool safe(const string& rel) {
    if (rel.empty() || rel[0] == '/' || rel.find_first_of("\\:") != string::npos) return false;
    return ("/" + rel + "/").find("/../") == string::npos;
}

bool exists(const wstring& p) {
    const DWORD a = GetFileAttributesW(p.c_str());
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

wstring reason(const wstring& what, DWORD e = GetLastError()) {
    wchar_t* text = nullptr;
    FormatMessageW(FORMAT_MESSAGE_ALLOCATE_BUFFER | FORMAT_MESSAGE_FROM_SYSTEM | FORMAT_MESSAGE_IGNORE_INSERTS, nullptr, e, 0,
                   reinterpret_cast<wchar_t*>(&text), 0, nullptr);
    wstring r = what + L"（错误 " + std::to_wstring(e) + L"）\n" + (text ? text : L"");
    LocalFree(text);
    while (!r.empty() && (r.back() == L'\n' || r.back() == L'\r')) r.pop_back();
    return r;
}

struct File {
    HANDLE h;
    File(const wstring& p, bool write = false, DWORD how = OPEN_EXISTING)
        : h(CreateFileW(p.c_str(), write ? GENERIC_READ | GENERIC_WRITE : GENERIC_READ, write ? 0 : FILE_SHARE_READ, nullptr, how,
                        FILE_ATTRIBUTE_NORMAL | FILE_FLAG_SEQUENTIAL_SCAN, nullptr)) {}
    ~File() { if (h != INVALID_HANDLE_VALUE) CloseHandle(h); }
    File(const File&) = delete;
    File& operator=(const File&) = delete;
    explicit operator bool() const { return h != INVALID_HANDLE_VALUE; }
    u64 size() const { LARGE_INTEGER n{}; GetFileSizeEx(h, &n); return n.QuadPart; }
    bool seek(u64 at) const { LARGE_INTEGER n; n.QuadPart = at; return SetFilePointerEx(h, n, nullptr, FILE_BEGIN) != FALSE; }
    bool write(const void* data, size_t n) const {
        DWORD done = 0;
        return WriteFile(h, data, static_cast<DWORD>(n), &done, nullptr) && done == n;
    }
};

BCRYPT_ALG_HANDLE algorithm() {
    static BCRYPT_ALG_HANDLE a = [] { BCRYPT_ALG_HANDLE h = nullptr; BCryptOpenAlgorithmProvider(&h, BCRYPT_SHA256_ALGORITHM, nullptr, 0); return h; }();
    return a;
}

struct Hash {
    BCRYPT_HASH_HANDLE h = nullptr;
    Hash() { BCryptCreateHash(algorithm(), &h, nullptr, 0, nullptr, 0, 0); }
    Hash(const Hash& o) { BCryptDuplicateHash(o.h, &h, nullptr, 0, 0); }
    Hash& operator=(const Hash&) = delete;
    ~Hash() { if (h) BCryptDestroyHash(h); }
    void add(const void* p, size_t n) { BCryptHashData(h, static_cast<PUCHAR>(const_cast<void*>(p)), static_cast<ULONG>(n), 0); }
    string text() {
        unsigned char d[32];
        string out;
        if (BCryptFinishHash(h, d, 32, 0)) return out;
        for (unsigned char c : d) { out += "0123456789abcdef"[c >> 4]; out += "0123456789abcdef"[c & 15]; }
        return out;
    }
};

string shaOf(const Bytes& b) { Hash h; h.add(b.data(), b.size()); return h.text(); }

using Read = std::function<void(u64)>;  // how many bytes were read just now

// Hashes from the place where the file stands, at most `limit` bytes.
bool hashInto(Hash& h, const File& f, u64 limit, const Read& read = {}) {
    Bytes b(1 << 20);
    while (limit) {
        DWORD n = 0;
        if (!ReadFile(f.h, b.data(), static_cast<DWORD>((std::min)(limit, u64(b.size()))), &n, nullptr)) return false;
        if (!n) break;
        h.add(b.data(), n);
        limit -= n;
        if (read) read(n);
    }
    return true;
}

string shaFile(const wstring& path, const Read& read = {}) {
    File f(path);
    Hash h;
    return f && hashInto(h, f, ~0ull, read) ? h.text() : string();
}

bool load(const wstring& path, Bytes& out, u64 from = 0) {
    File f(path);
    if (!f) return false;
    const u64 size = f.size();
    if (size < from || size - from > 0x10000000) { SetLastError(ERROR_INVALID_DATA); return false; }
    out.resize(static_cast<size_t>(size - from));
    DWORD n = 0;
    return f.seek(from) && ReadFile(f.h, out.data(), static_cast<DWORD>(out.size()), &n, nullptr) && n == out.size();
}

void makeFolders(const wstring& file) {
    for (size_t at = 3; (at = file.find(L'\\', at)) != wstring::npos; ++at) CreateDirectoryW(file.substr(0, at).c_str(), nullptr);
}

// Windows keeps a font of the game open until the user signs out. Such a file can be renamed, but not replaced.
bool moveAside(const wstring& path) {
    for (int n = 1; n < 1000; ++n) {
        const wstring aside = path + L".tle-old-" + std::to_wstring(n);
        if (GetFileAttributesW(aside.c_str()) != INVALID_FILE_ATTRIBUTES) continue;
        if (!MoveFileExW(path.c_str(), aside.c_str(), 0)) return false;
        if (!DeleteFileW(aside.c_str())) MoveFileExW(aside.c_str(), nullptr, MOVEFILE_DELAY_UNTIL_REBOOT);
        return true;
    }
    return false;
}

bool store(const wstring& path, const void* data, size_t size) {
    makeFolders(path);
    const wstring staged = path + kNew;
    step();
    bool ok;
    {
        File f(staged, true, CREATE_ALWAYS);
        ok = f && f.write(data, size) && FlushFileBuffers(f.h);
    }
    step();
    if (ok && !MoveFileExW(staged.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        const DWORD e = GetLastError();
        ok = moveAside(path) && MoveFileExW(staged.c_str(), path.c_str(), MOVEFILE_WRITE_THROUGH);
        if (!ok) SetLastError(e);
    }
    if (!ok) { const DWORD e = GetLastError(); DeleteFileW(staged.c_str()); SetLastError(e); }
    return ok;
}

bool storeTail(const wstring& path, u64 keep, const Bytes& tail) {
    step();
    File f(path, true);
    if (!f || f.size() < keep || !f.seek(keep)) return false;
    if (g_stopAt) {  // tests: stop in the middle as well
        f.write(tail.data(), tail.size() / 2);
        step();
        f.seek(keep);
    }
    return f.write(tail.data(), tail.size()) && SetEndOfFile(f.h) && FlushFileBuffers(f.h);
}

// ---- journal.json: objects, strings, whole numbers, true, false and null

struct Json {
    enum Kind { Null, Text, Number, Bool, Object } kind = Null;
    string text;  // also the digits, or "true"
    std::vector<std::pair<string, Json>> members;
    Json() = default;
    Json(const string& s) : kind(Text), text(s) {}
    Json(u64 n) : kind(Number), text(std::to_string(n)) {}
    const Json* get(const string& name) const {
        for (const auto& m : members) if (m.first == name) return &m.second;
        return nullptr;
    }
    string str(const string& name) const { const Json* j = get(name); return j && j->kind != Null ? j->text : string(); }
    Json& at(const string& name) {
        kind = Object;
        for (auto& m : members) if (m.first == name) return m.second;
        members.emplace_back(name, Json());
        return members.back().second;
    }
};

bool parse(const string& s, size_t& i, Json& out, int depth = 0) {
    const auto space = [&] { while (i < s.size() && strchr(" \t\r\n", s[i])) ++i; };
    const auto quoted = [&](string& to) {
        if (i >= s.size() || s[i] != '"') return false;
        for (++i; i < s.size() && s[i] != '"'; ++i) {
            if (s[i] == '\\') { if (++i >= s.size() || !strchr("\"\\/", s[i])) return false; }
            to += s[i];
        }
        return i < s.size() && s[i++] == '"';
    };
    space();
    if (i >= s.size() || depth > 8) return false;
    if (s[i] == '"') { out.kind = Json::Text; return quoted(out.text); }
    if (s[i] == '{') {
        out.kind = Json::Object;
        ++i; space();
        if (i < s.size() && s[i] == '}') { ++i; return true; }
        for (;;) {
            string name;
            Json value;
            space();
            if (!quoted(name)) return false;
            space();
            if (i >= s.size() || s[i++] != ':' || !parse(s, i, value, depth + 1)) return false;
            out.members.emplace_back(name, value);
            space();
            if (i >= s.size()) return false;
            if (s[i] == ',') { ++i; continue; }
            return s[i++] == '}';
        }
    }
    const size_t from = i;
    while (i < s.size() && (isalnum(static_cast<unsigned char>(s[i])) || s[i] == '-')) ++i;
    const string word = s.substr(from, i - from);
    if (word == "null") return true;
    out.text = word;
    if (word == "true" || word == "false") { out.kind = Json::Bool; return true; }
    out.kind = Json::Number;
    return !word.empty() && word.find_first_not_of("0123456789") == string::npos;
}

void print(const Json& j, string& to, int depth = 0) {
    const auto quoted = [&](const string& s) { to += '"'; for (char c : s) { if (c == '"' || c == '\\') to += '\\'; to += c; } to += '"'; };
    if (j.kind == Json::Text) quoted(j.text);
    else if (j.kind == Json::Null) to += "null";
    else if (j.kind != Json::Object) to += j.text;
    else {
        to += '{';
        for (size_t i = 0; i < j.members.size(); ++i) {
            to += (i ? ",\n" : "\n") + string(depth + 1, ' ');
            quoted(j.members[i].first);
            to += ": ";
            print(j.members[i].second, to, depth + 1);
        }
        to += "\n" + string(depth, ' ') + "}";
    }
}

// A missing journal is an empty one; false when it cannot be understood.
bool readJournal(const wstring& game, Json& out) {
    const wstring path = game + kBackup + kJournal;
    out = Json();
    out.at("files").kind = Json::Object;
    if (!exists(path)) return true;
    Bytes b;
    if (!load(path, b)) return false;
    const string s(b.begin(), b.end());
    size_t i = 0;
    Json j;
    const Json* files = nullptr;
    if (!parse(s, i, j) || !(files = j.get("files")) || files->kind != Json::Object) return false;
    for (const auto& f : files->members) if (!safe(f.first) || f.second.kind != Json::Object) return false;
    out = j;
    return true;
}

bool writeJournal(const wstring& game, const Json& j) {
    string s;
    print(j, s);
    return store(game + kBackup + kJournal, s.data(), s.size());
}

u64 number(const Json& j, const char* name) { return strtoull(j.str(name).c_str(), nullptr, 10); }

// ---- the state of one file

struct Found {
    enum Kind { Target, Original, Older, Absent, Broken, Unknown } kind = Unknown;
    // Older: another version of ours. Broken: an archive whose new end was not written completely. Both have a good backup.
    string sha256;
};

wstring backupOf(const wstring& game, const string& path, bool tail) { return game + kBackup + local(path) + (tail ? kTail : L""); }

bool journalKnows(const Json* entry, const string& sha) {
    return entry && !sha.empty() && (sha == entry->str("payload_sha256") || sha == entry->str("replacing_sha256"));
}

Found look(const wstring& game, const Item& item, const Json& journal, const Read& read = {}) {
    Found f;
    const wstring path = game + local(item.path);
    const Json* entry = journal.get("files")->get(item.path);
    if (!exists(path)) {
        f.kind = item.op == Item::Add ? Found::Absent
               : item.op == Item::Replace && shaFile(backupOf(game, item.path, false)) == item.original ? Found::Older : Found::Unknown;
        return f;
    }
    string restored;  // the hash that the archive has once the backup of its end is back
    if (item.op == Item::Tail) {
        File in(path);
        Hash h;
        const u64 keep = entry && number(*entry, "keep") ? number(*entry, "keep") : item.keep;
        if (!in || !hashInto(h, in, keep, read)) return f;
        Hash other(h);
        if (!hashInto(h, in, ~0ull, read)) return f;
        f.sha256 = h.text();
        File tail(backupOf(game, item.path, true));
        if (entry && in.size() >= keep && tail && hashInto(other, tail, ~0ull)) restored = other.text();
    } else f.sha256 = shaFile(path, read);
    if (f.sha256.empty()) return f;
    if (f.sha256 == item.sha256) f.kind = Found::Target;
    else if (f.sha256 == item.original) f.kind = Found::Original;
    else if (item.op == Item::Tail) f.kind = restored != item.original ? Found::Unknown : journalKnows(entry, f.sha256) ? Found::Older : Found::Broken;
    else if (journalKnows(entry, f.sha256) && (item.op == Item::Add || shaFile(backupOf(game, item.path, false)) == item.original)) f.kind = Found::Older;
    return f;
}

// For the window: does not read the whole archive when its size and its end already tell.
Found glance(const wstring& game, const Item& item, const Json& journal) {
    if (item.op == Item::Tail) {
        File in(game + local(item.path));
        Hash h;
        if (in && in.size() >= item.keep && in.size() - item.keep < 0x4000000 && in.seek(item.keep) && hashInto(h, in, ~0ull)) {
            Found f;
            f.sha256 = h.text();
            f.kind = f.sha256 == item.dataSha256 && in.size() == item.size ? Found::Target : f.sha256 == item.originalTail ? Found::Original : Found::Unknown;
            if (f.kind != Found::Unknown) return f;
        }
    }
    return look(game, item, journal);
}

// ---- package

UINT CALLBACK extractOne(PVOID context, UINT message, UINT_PTR p1, UINT_PTR) {
    if (message == SPFILENOTIFY_FILEINCABINET) {
        wcscpy_s(reinterpret_cast<FILE_IN_CABINET_INFO_W*>(p1)->FullTargetName, static_cast<const wchar_t*>(context));
        return FILEOP_DOIT;
    }
    if (message == SPFILENOTIFY_FILEEXTRACTED) return reinterpret_cast<FILEPATHS_W*>(p1)->Win32Error;
    return NO_ERROR;
}

bool unpack(const Payload& payload, Bytes& data, wstring& error) {
    if (shaOf(payload.cab) != payload.cabSha256) { error = L"安装程序已损坏，请重新下载"; return false; }
    wchar_t temp[MAX_PATH], cab[MAX_PATH], out[MAX_PATH];
    if (!GetTempPathW(MAX_PATH, temp) || !GetTempFileNameW(temp, L"tle", 0, cab)) { error = reason(L"无法创建临时文件"); return false; }
    bool ok = GetTempFileNameW(temp, L"tle", 0, out) != 0;
    if (ok) {
        {
            File f(cab, true, CREATE_ALWAYS);
            ok = f && f.write(payload.cab.data(), payload.cab.size());
        }
        ok = ok && SetupIterateCabinetW(cab, 0, extractOne, out) && load(out, data);
    }
    if (!ok) error = reason(L"无法解开安装文件");
    DeleteFileW(cab);
    DeleteFileW(out);
    return ok;
}

unsigned long word(const unsigned char* p) { return p[0] | p[1] << 8 | p[2] << 16 | static_cast<unsigned long>(p[3]) << 24; }

// Delta: records of three numbers (place in the original, bytes to copy, new bytes that follow) and the new bytes.
bool build(const Item& item, const Bytes& data, const Bytes& original, Bytes& out) {
    if (item.at > data.size() || item.length > data.size() - item.at) return false;
    const unsigned char *p = data.data() + item.at, *end = p + item.length;
    if (!item.delta) out.assign(p, end);
    else for (out.clear(); p != end;) {
        if (end - p < 12) return false;
        const size_t from = word(p), copy = word(p + 4), fresh = word(p + 8);
        p += 12;
        if (from > original.size() || copy > original.size() - from || fresh > static_cast<size_t>(end - p)) return false;
        out.insert(out.end(), original.begin() + from, original.begin() + from + copy);
        out.insert(out.end(), p, p + fresh);
        p += fresh;
    }
    return shaOf(out) == (item.op == Item::Tail ? item.dataSha256 : item.sha256);
}

bool gameRunning() {
    HANDLE s = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (s == INVALID_HANDLE_VALUE) return false;
    PROCESSENTRY32W p{sizeof p};
    bool found = false;
    for (BOOL ok = Process32FirstW(s, &p); ok && !found; ok = Process32NextW(s, &p)) found = !_wcsicmp(p.szExeFile, kExe);
    CloseHandle(s);
    return found;
}

// Whether this process may write in the game folder. The archive is opened as well, since it is changed in place.
bool mayWrite(const wstring& game) {
    const wstring probe = game + L"\\_tle_zh_cn.probe";
    HANDLE h = CreateFileW(probe.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_ALWAYS, FILE_FLAG_DELETE_ON_CLOSE, nullptr);
    if (h == INVALID_HANDLE_VALUE) return GetLastError() != ERROR_ACCESS_DENIED;
    CloseHandle(h);
    h = CreateFileW((game + L"\\roms\\BG.zip").c_str(), GENERIC_READ | GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (h == INVALID_HANDLE_VALUE) return GetLastError() != ERROR_ACCESS_DENIED;
    CloseHandle(h);
    return true;
}

// ---- the copy of the biographies in the user's folder, which also holds what is unlocked

string inside(const string& s, const string& tag, size_t* from = nullptr, size_t* to = nullptr) {
    const size_t a = s.find("<" + tag + ">"), b = a == string::npos ? a : s.find("</" + tag + ">", a);
    if (b == string::npos) return {};
    const size_t start = a + tag.size() + 2;
    if (from) { *from = start; *to = b; }
    return s.substr(start, b - start);
}

string trimmed(string s) {
    const size_t a = s.find_first_not_of(" \t\r\n");
    return a == string::npos ? string() : s.substr(a, s.find_last_not_of(" \t\r\n") - a + 1);
}

void syncBiographies(const wstring& game) {
    wstring folder = g_userFolder;
    if (folder.empty()) {
        wchar_t b[MAX_PATH];
        const DWORD n = GetEnvironmentVariableW(L"LOCALAPPDATA", b, MAX_PATH);
        if (!n || n >= MAX_PATH) return;
        folder = b;
    }
    const wstring path = folder + L"\\TheLastExpressSteam\\bio_en.xml";
    Bytes a, b;
    if (!exists(path) || !load(path, a) || !load(game + local(kBio), b)) return;
    string user(a.begin(), a.end());
    const string old = user, source(b.begin(), b.end());
    std::map<string, string> blocks;
    for (size_t at = 0; (at = source.find("<bio>", at)) != string::npos;) {
        const string block = inside(source.substr(at), "bio");
        blocks[trimmed(inside(block, "num"))] = block;
        at += 5 + block.size();
    }
    for (size_t at = 0; (at = user.find("<bio>", at)) != string::npos;) {
        string block = inside(user.substr(at), "bio");
        const size_t length = block.size();
        const auto from = blocks.find(trimmed(inside(block, "num")));
        if (from != blocks.end())
            for (const char* tag : {"name", "body"}) {
                size_t x = 0, y = 0;
                inside(from->second, tag, &x, &y);
                if (!y) continue;
                const string text = from->second.substr(x, y - x);
                x = y = 0;
                inside(block, tag, &x, &y);
                if (y) block.replace(x, y - x, text);
            }
        user.replace(at + 5, length, block);
        at += 5 + block.size();
    }
    if (user != old) store(path, user.data(), user.size());
}

// Puts back what the journal lists. `only`: leave the paths of this package alone.
bool restore(const wstring& game, const string& path, const Json& entry, const string& now, wstring& error) {
    const wstring target = game + local(path);
    const string op = entry.str("operation"), original = entry.str("original_sha256");
    if (op == "add") {
        if (now.empty() && !exists(target)) return true;
        step();
        if (DeleteFileW(target.c_str()) || moveAside(target)) return true;
        error = reason(L"无法删除 " + wide(path));
        return false;
    }
    Bytes b;
    const bool tail = op == "tail";
    if (!load(backupOf(game, path, tail), b) || (!tail && shaOf(b) != original)) { error = wide(path) + L" 的备份缺失或已损坏"; return false; }
    if (!(tail ? storeTail(target, number(entry, "keep"), b) : store(target, b.data(), b.size()))) {
        error = reason(L"无法还原 " + wide(path));
        return false;
    }
    if (tail && shaFile(target) != original) { error = wide(path) + L" 还原后与原版不一致"; return false; }
    return true;
}

wstring trimSlash(wstring p) { while (!p.empty() && p.back() == L'\\') p.pop_back(); return p; }

wstring registry(HKEY root, const wchar_t* key, const wchar_t* value) {
    wchar_t b[MAX_PATH * 2];
    DWORD size = sizeof b;
    return RegGetValueW(root, key, value, RRF_RT_REG_SZ, nullptr, b, &size) ? wstring() : b;
}

}  // namespace

bool readPayload(const string& info, Bytes cab, Payload& out) {
    out = Payload();
    out.cab = std::move(cab);
    std::vector<std::vector<string>> rows;
    for (size_t at = 0, end; (end = info.find('\n', at)) != string::npos; at = end + 1) {
        std::vector<string> row(1);
        for (size_t i = at; i < end; ++i) if (info[i] == '\t') row.emplace_back(); else row.back() += info[i];
        rows.push_back(row);
    }
    if (rows.size() < 2 || rows[0].size() != 3) return false;
    out.version = rows[0][0];
    out.input = rows[0][1];
    out.cabSha256 = rows[0][2];
    for (size_t i = 1; i < rows.size(); ++i) {
        const auto& r = rows[i];
        if (r.size() != 11 || !safe(r[1])) return false;
        const auto n = [](const string& s) { return strtoull(s.c_str(), nullptr, 10); };
        out.items.push_back({r[0] == "tail" ? Item::Tail : r[0] == "add" ? Item::Add : Item::Replace, r[1], r[2], r[3], n(r[4]), n(r[5]), r[6],
                             r[7] == "delta", static_cast<size_t>(n(r[8])), static_cast<size_t>(n(r[9])), r[10]});
    }
    return true;
}

bool hasBackup(const wstring& game) { return exists(game + kBackup + kJournal); }

State inspect(const wstring& game, const Payload& payload, wstring* file) {
    if (game.empty() || !exists(game + L"\\" + kExe) || !exists(game + L"\\roms\\BG.zip")) return State::NoGame;
    Json journal;
    if (!readJournal(game, journal)) { if (file) *file = wstring(kBackup + 1) + kJournal; return State::Unsupported; }
    size_t ours = 0, original = 0, older = 0;
    for (const Item& item : payload.items) {
        const Found f = glance(game, item, journal);
        if (f.kind == Found::Unknown) { if (file) *file = wide(item.path); return State::Unsupported; }
        if (f.kind == Found::Target) ++ours;
        else if (f.kind == Found::Original || f.kind == Found::Absent) ++original;
        else ++older;
    }
    if (ours == payload.items.size()) return State::Installed;
    return older ? State::Other : ours ? State::Partial : State::Ready;
}

wstring describe(State state, const wstring& file) {
    switch (state) {
    case State::NoGame: return L"这个目录里没有找到游戏，请点“更改”选择游戏的安装目录";
    case State::Ready: return L"找到游戏了，可以安装";
    case State::Installed: return L"汉化已经装好，从 Steam 启动游戏就行";
    case State::Partial: return L"有一部分汉化文件被还原了，点“修复”补上";
    case State::Other: return L"装的是其他版本的汉化，点“更新”换成这一版";
    case State::Unsupported: return file + L" 不是支持的版本。请先在 Steam 里验证游戏文件完整性，再来安装";
    }
    return {};
}

Result install(const wstring& game, const Payload& payload, const Progress& progress) {
    const auto tell = [&](int percent, const wchar_t* what) { if (progress) progress(percent, what); };
    if (!exists(game + L"\\" + kExe)) return {false, describe(State::NoGame, {})};
    if (gameRunning()) return {false, L"游戏正在运行，请先退出"};
    if (!mayWrite(game)) return {false, L"没有写入游戏目录的权限", true};
    tell(0, L"正在核对游戏文件");
    Json journal;
    if (!readJournal(game, journal)) return {false, L"备份目录里的 journal.json 无法读取，没有改动任何文件"};

    // Look at everything before the first change.
    u64 total = 0, done = 0;
    for (const Item& i : payload.items) total += i.size;
    const auto count = [&](int from, int to, const wchar_t* what) {
        done = 0;
        return [&, from, to, what](u64 n) { done += n; tell(from + static_cast<int>((to - from) * (std::min)(1.0, double(done) / total)), what); };
    };
    std::vector<Found> found;
    const Read reading = count(0, 35, L"正在核对游戏文件");
    bool all = true;
    for (const Item& item : payload.items) {
        found.push_back(look(game, item, journal, reading));
        if (found.back().kind == Found::Unknown) return {false, describe(State::Unsupported, wide(item.path)) + L"\n没有改动任何文件"};
        all = all && found.back().kind == Found::Target;
    }
    // Files of an older version that this one no longer has.
    std::vector<string> dropped;
    for (const auto& f : journal.get("files")->members)
        if (std::none_of(payload.items.begin(), payload.items.end(), [&](const Item& i) { return i.path == f.first; })) dropped.push_back(f.first);
    for (const Item& item : payload.items) DeleteFileW((game + local(item.path) + kNew).c_str());  // left by an interrupted run
    all = all && std::all_of(payload.items.begin(), payload.items.end(), [&](const Item& i) { return journal.get("files")->get(i.path) != nullptr; });
    if (all && dropped.empty()) {
        syncBiographies(game);
        tell(100, L"完成");
        return {true, L"汉化已经装好，不需要改动"};
    }
    ULARGE_INTEGER space{};
    if (GetDiskFreeSpaceExW(game.c_str(), &space, nullptr, nullptr) && space.QuadPart < 100ull << 20) return {false, L"磁盘空间不足，请至少留出 100 MB"};
    tell(36, L"正在解开汉化文件");
    Bytes data;
    wstring error;
    if (!unpack(payload, data, error)) return {false, error};

    // Back up the originals and build every new file in memory.
    std::vector<Bytes> ready(payload.items.size());
    Json next = journal;
    next.at("input_manifest") = Json(payload.input);
    next.at("version") = Json(payload.version);
    for (size_t i = 0; i < payload.items.size(); ++i) {
        const Item& item = payload.items[i];
        const Found& f = found[i];
        tell(40 + static_cast<int>(15 * i / payload.items.size()), L"正在备份原版文件");
        // A finished file without a record still gets one: the removal then says that its backup is missing.
        if (f.kind == Found::Target && next.at("files").get(item.path)) continue;
        const wstring path = game + local(item.path);
        Bytes original;
        if (f.kind != Found::Target) {
            if (item.op != Item::Add) {
                const bool tail = item.op == Item::Tail;
                const wstring backup = backupOf(game, item.path, tail);
                const bool good = f.kind == Found::Older || f.kind == Found::Broken;  // look() has compared the backup
                if (!load(good ? backup : path, original, good || !tail ? 0 : item.keep) || shaOf(original) != (tail ? item.originalTail : item.original))
                    return {false, L"无法读取 " + wide(item.path) + L" 的原版内容，游戏文件没有改动"};
                if (!good && (!store(backup, original.data(), original.size()) || shaFile(backup) != shaOf(original)))
                    return {false, reason(L"无法备份 " + wide(item.path)) + L"\n游戏文件没有改动"};
            }
            if (!build(item, data, original, ready[i])) return {false, L"安装程序里的 " + wide(item.path) + L" 校验失败，请重新下载。游戏文件没有改动"};
        }
        Json& entry = next.at("files").at(item.path);
        entry = Json();
        entry.at("operation") = Json(string(item.op == Item::Tail ? "tail" : item.op == Item::Add ? "add" : "replace"));
        entry.at("original_sha256") = item.op == Item::Add ? Json() : Json(item.original);
        entry.at("payload_sha256") = Json(item.sha256);
        if (item.op == Item::Tail) entry.at("keep") = Json(item.keep);
        if (f.kind == Found::Older || f.kind == Found::Broken) entry.at("replacing_sha256") = Json(f.sha256);
    }
    data = Bytes();
    if (!writeJournal(game, next)) return {false, reason(L"无法写入安装记录") + L"\n游戏文件没有改动"};

    const wchar_t* undo = L"\n已经写入的部分可以点“卸载”还原，也可以重新安装";
    for (size_t i = 0; i < payload.items.size(); ++i) {
        const Item& item = payload.items[i];
        tell(55 + static_cast<int>(10 * i / payload.items.size()), L"正在写入汉化文件");
        if (found[i].kind == Found::Target) continue;
        const wstring path = game + local(item.path);
        if (!(item.op == Item::Tail ? storeTail(path, item.keep, ready[i]) : store(path, ready[i].data(), ready[i].size())))
            return {false, reason(L"无法写入 " + wide(item.path)) + undo};
        ready[i] = Bytes();
    }
    Json& files = next.at("files");
    for (const string& path : dropped) {
        const Json entry = *files.get(path);
        const string now = shaFile(game + local(path));
        if (journalKnows(&entry, now) && !restore(game, path, entry, now, error)) return {false, error + undo};
        files.members.erase(std::find_if(files.members.begin(), files.members.end(), [&](const auto& m) { return m.first == path; }));
        DeleteFileW(backupOf(game, path, entry.str("operation") == "tail").c_str());
    }
    const Read checking = count(65, 99, L"正在检查写入结果");
    for (const Item& item : payload.items)
        if (shaFile(game + local(item.path), checking) != item.sha256) return {false, wide(item.path) + L" 写入后校验失败" + undo};
    for (auto& f : files.members) {
        auto& m = f.second.members;
        m.erase(std::remove_if(m.begin(), m.end(), [](const auto& x) { return x.first == "replacing_sha256"; }), m.end());
    }
    if (!writeJournal(game, next)) return {false, reason(L"无法写入安装记录") + undo};
    syncBiographies(game);
    tell(100, L"完成");
    return {true, L"安装完成，从 Steam 启动游戏就行"};
}

Result uninstall(const wstring& game, const Progress& progress) {
    const auto tell = [&](int percent, const wchar_t* what) { if (progress) progress(percent, what); };
    if (!hasBackup(game)) return {false, L"没有找到备份。可以在 Steam 里验证游戏文件完整性来恢复原版"};
    if (gameRunning()) return {false, L"游戏正在运行，请先退出"};
    if (!mayWrite(game)) return {false, L"没有写入游戏目录的权限", true};
    Json journal;
    if (!readJournal(game, journal)) return {false, L"备份目录里的 journal.json 无法读取，没有改动任何文件。可以在 Steam 里验证游戏文件完整性来恢复原版"};
    const auto& files = journal.get("files")->members;
    wstring kept, error;
    size_t i = 0;
    for (const auto& f : files) {
        tell(static_cast<int>(95 * i++ / files.size()), L"正在还原原版文件");
        const string op = f.second.str("operation");
        Item item{};
        item.op = op == "tail" ? Item::Tail : op == "add" ? Item::Add : Item::Replace;
        item.path = f.first;
        item.original = f.second.str("original_sha256");
        item.keep = number(f.second, "keep");
        const Found now = look(game, item, journal);
        if (now.kind == Found::Original || now.kind == Found::Absent) continue;
        if (now.kind == Found::Unknown || now.kind == Found::Target) { kept += L"\n" + wide(f.first); continue; }
        if (!restore(game, f.first, f.second, now.sha256, error)) return {false, error + L"\n备份还在，可以再试一次"};
    }
    syncBiographies(game);
    if (!kept.empty()) return {false, L"这些文件在安装后被改过，或者备份不见了，所以没有动它们。可以在 Steam 里验证游戏文件完整性来恢复原版：" + kept};
    if (journal.str("scaling") == "true") fixScaling(game, false);
    // Only what the installer has put there; the journal goes last.
    std::vector<wstring> folders;
    const wstring root = game + kBackup;
    for (const auto& f : files) {
        DeleteFileW((game + local(f.first) + kNew).c_str());
        const wstring path = backupOf(game, f.first, f.second.str("operation") == "tail");
        DeleteFileW(path.c_str());
        DeleteFileW((path + kNew).c_str());
        for (size_t at = path.rfind(L'\\'); at != wstring::npos && at > root.size(); at = path.rfind(L'\\', at - 1)) folders.push_back(path.substr(0, at));
    }
    std::sort(folders.begin(), folders.end(), [](const wstring& a, const wstring& b) { return a.size() > b.size(); });
    for (const wstring& f : folders) RemoveDirectoryW(f.c_str());
    step();
    DeleteFileW((root + kJournal + kNew).c_str());
    DeleteFileW((root + kJournal).c_str());
    RemoveDirectoryW(root.c_str());
    tell(100, L"完成");
    return {true, L"已经恢复原版"};
}

// ---- display scaling

static std::vector<wstring> scalingFlags(const wstring& game) {
    std::vector<wstring> all;
    wstring flags = registry(HKEY_CURRENT_USER, kLayers, (game + L"\\" + kExe).c_str()), one;
    for (wchar_t c : flags + L" ") {
        if (c != L' ') { one += c; continue; }
        if (!one.empty() && one != L"~") all.push_back(one);
        one.clear();
    }
    return all;
}

bool scalingFixed(const wstring& game) {
    const auto flags = scalingFlags(game);
    return std::find(flags.begin(), flags.end(), kFlag) != flags.end();
}

bool fixScaling(const wstring& game, bool on) {
    auto flags = scalingFlags(game);
    flags.erase(std::remove(flags.begin(), flags.end(), kFlag), flags.end());
    if (on) flags.push_back(kFlag);
    HKEY k;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, kLayers, 0, nullptr, 0, KEY_SET_VALUE, nullptr, &k, nullptr)) return false;
    const wstring name = game + L"\\" + kExe;
    wstring value = L"~";
    for (const wstring& f : flags) value += L" " + f;
    const LSTATUS e = flags.empty() ? RegDeleteValueW(k, name.c_str())
        : RegSetValueExW(k, name.c_str(), 0, REG_SZ, reinterpret_cast<const BYTE*>(value.c_str()), static_cast<DWORD>((value.size() + 1) * sizeof(wchar_t)));
    RegCloseKey(k);
    return !e || (flags.empty() && e == ERROR_FILE_NOT_FOUND);
}

bool noteScaling(const wstring& game) {
    Json journal;
    if (!hasBackup(game) || !readJournal(game, journal)) return false;
    Json& j = journal.at("scaling");
    j.kind = Json::Bool;
    j.text = "true";
    return writeJournal(game, journal);
}

// ---- where the game is

wstring findGame() {
    const wchar_t place[] = L"\\steamapps\\common\\LastExpress";
    std::vector<wstring> places;
    wstring steam = registry(HKEY_CURRENT_USER, L"Software\\Valve\\Steam", L"SteamPath");
    std::replace(steam.begin(), steam.end(), L'/', L'\\');
    if (steam.empty()) steam = registry(HKEY_LOCAL_MACHINE, L"SOFTWARE\\Valve\\Steam", L"InstallPath");
    if (!steam.empty()) {
        places.push_back(steam + place);
        Bytes b;
        if (load(steam + L"\\steamapps\\libraryfolders.vdf", b)) {
            const string text(b.begin(), b.end());
            for (size_t at = 0; (at = text.find("\"path\"", at)) != string::npos;) {
                const size_t from = text.find('"', at + 6), to = from == string::npos ? from : text.find('"', from + 1);
                if (to == string::npos) break;
                string p;
                for (size_t i = from + 1; i < to; ++i) { if (text[i] == '\\' && i + 1 < to) ++i; p += text[i]; }
                places.push_back(trimSlash(wide(p)) + place);
                at = to;
            }
        }
    }
    for (const wstring& p : places) if (exists(p + L"\\" + kExe)) return p;
    return {};
}
