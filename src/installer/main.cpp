#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <windowsx.h>
#include <objidl.h>
#include <shellapi.h>
#include <shlobj.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <memory>
#include <mutex>
#include <thread>
#pragma warning(push, 3)
namespace Gdiplus { using std::max; using std::min; }
#include <gdiplus.h>
#pragma warning(pop)
#include "core.h"
#include "paper.h"
#include "resource.h"
#include "version.h"

#define WM_LOOKED (WM_APP + 1)    // wParam: number of the question, lParam: State
#define WM_PROGRESS (WM_APP + 2)  // wParam: percent
#define WM_FINISHED (WM_APP + 3)  // lParam: Result*, to be deleted
#define TIMER_TRAIN 1
#define TIMER_LOOK 2

using namespace Gdiplus;
using std::wstring;

static const wchar_t kTitle[] = L"" TITLE_TEXT;
static const wchar_t kBlog[] = L"https://blog.blfy.cc/";
static Payload g_payload;
static HFONT g_path;
static HBITMAP g_panel, g_frames[FRAMES];
static double g_scale = 1;  // pixels of the window per pixel in resource.h
static int g_frame;
static bool g_moving = true;
static std::unique_ptr<PrivateFontCollection> g_fonts;

static std::mutex g_lock;       // guards g_file and g_step, which the other thread writes
static wstring g_file, g_step;
static std::atomic<int> g_question;
static int g_percent = -1;      // -1: nothing is running
static bool g_scaling, g_canScale;
static wstring g_status;
static State g_state = State::NoGame;
static int g_automatic;         // the action to go on with after the restart with more rights
static bool g_raised;

struct Box { int x, y, w, h; };
static Box scaled(Box b) {
    const auto s = [](int v) { return static_cast<int>(v * g_scale + 0.5); };
    return {s(b.x), s(b.y), s(b.w), s(b.h)};
}

static std::vector<unsigned char> resource(int id) {
    HRSRC r = FindResourceW(nullptr, MAKEINTRESOURCEW(id), RT_RCDATA);
    auto p = static_cast<const unsigned char*>(LockResource(LoadResource(nullptr, r)));
    return std::vector<unsigned char>(p, p + SizeofResource(nullptr, r));
}

static wstring folder(HWND w) {
    wchar_t b[1024];
    GetDlgItemTextW(w, IDC_FOLDER, b, 1024);
    wstring s = b;
    s.erase(std::remove(s.begin(), s.end(), L'"'), s.end());
    while (!s.empty() && (s.back() == L'\\' || s.back() == L'/' || s.back() == L' ')) s.pop_back();
    while (!s.empty() && s.front() == L' ') s.erase(0, 1);
    return s;
}

// A picture from the resources in the size it needs.
static HBITMAP picture(int id, Box size) {
    const auto data = resource(id);
    HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, data.size());
    if (!memory) return nullptr;
    memcpy(GlobalLock(memory), data.data(), data.size());
    GlobalUnlock(memory);
    IStream* stream = nullptr;
    if (FAILED(CreateStreamOnHGlobal(memory, TRUE, &stream))) return nullptr;
    HBITMAP out = nullptr;
    {
        Bitmap source(stream), page(size.w, size.h, PixelFormat32bppRGB);
        Graphics g(&page);
        g.SetInterpolationMode(InterpolationModeHighQualityBicubic);
        g.SetPixelOffsetMode(PixelOffsetModeHighQuality);
        ImageAttributes edge;
        edge.SetWrapMode(WrapModeTileFlipXY);
        g.DrawImage(&source, Rect(0, 0, size.w, size.h), 0, 0, source.GetWidth(), source.GetHeight(), UnitPixel, &edge);
        page.GetHBITMAP(Color(0, 0, 0), &out);
    }
    stream->Release();
    return out;
}

static void paintScene(HDC to, int x, int y) {
    const Box b = scaled({R_SCENE});
    if (!g_frames[g_frame]) g_frames[g_frame] = picture(IDR_FRAME + g_frame, b);
    HDC from = CreateCompatibleDC(to);
    HGDIOBJ old = SelectObject(from, g_frames[g_frame]);
    BitBlt(to, x, y, b.w, b.h, from, 0, 0, SRCCOPY);
    SelectObject(from, old);
    DeleteDC(from);
}

static void paintPanel(HDC to, int x, int y) {  // x, y: where the window begins, seen from `to`
    const Box b = scaled({R_WINDOW}), s = scaled({R_SCENE});
    HDC from = CreateCompatibleDC(to);
    HGDIOBJ old = SelectObject(from, g_panel);
    BitBlt(to, x, y + s.h, b.w, b.h - s.h, from, 0, s.h, SRCCOPY);
    SelectObject(from, old);
    DeleteDC(from);
}

static const Color kInk(18, 14, 22), kGold(222, 164, 58), kGoldDark(138, 82, 22), kGoldLight(255, 226, 146), kCream(246, 234, 204);

static void write(Graphics& g, const wstring& text, RectF at, REAL size, Color color, bool middle) {
    FontFamily family;
    int found = 0;
    if (g_fonts) g_fonts->GetFamilies(1, &family, &found);
    StringFormat format;
    format.SetLineAlignment(StringAlignmentCenter);
    format.SetAlignment(middle ? StringAlignmentCenter : StringAlignmentNear);
    if (middle) format.SetFormatFlags(StringFormatFlagsNoWrap);
    GraphicsPath path;
    path.AddString(text.c_str(), -1, found ? &family : FontFamily::GenericSerif(), FontStyleRegular, size, at, &format);
    Pen around(kInk, size * 0.13f);
    around.SetLineJoin(LineJoinRound);
    g.DrawPath(&around, &path);
    SolidBrush brush(color);
    g.FillPath(&brush, &path);
}

// A closed outline as if drawn by hand: the corners are round and the sides are not quite straight.
static void handBox(GraphicsPath& path, REAL x, REAL y, REAL r, REAL b, REAL corner, int seed) {
    PointF p[24];
    int n = 0;
    const auto wave = [&](int i) { return static_cast<REAL>(sin(seed * 1.7 + i * 2.4) * g_scale * 0.7); };
    const auto add = [&](REAL px, REAL py) { p[n] = {px + wave(n), py + wave(n + 7)}; ++n; };
    const REAL w = r - x, h = b - y;
    add(x + corner, y); add(x + w * 0.35f, y); add(x + w * 0.7f, y); add(r - corner, y); add(r - corner * 0.25f, y + corner * 0.25f);
    add(r, y + corner); add(r, y + h * 0.5f); add(r, b - corner); add(r - corner * 0.25f, b - corner * 0.25f);
    add(r - corner, b); add(x + w * 0.62f, b); add(x + w * 0.3f, b); add(x + corner, b); add(x + corner * 0.25f, b - corner * 0.25f);
    add(x, b - corner); add(x, y + h * 0.5f); add(x, y + corner); add(x + corner * 0.25f, y + corner * 0.25f);
    path.AddClosedCurve(p, n, 0.45f);
}

static wstring caption(HWND item) {
    wchar_t text[64];
    GetWindowTextW(item, text, 64);
    const wstring s = text;
    return s.substr(0, s.find(L"(&"));  // the letter for the keyboard is not drawn
}

static void drawButton(Graphics& g, const DRAWITEMSTRUCT& d, REAL width, REAL height) {
    const REAL s = static_cast<REAL>(g_scale), shadow = 3 * s;
    const bool off = (d.itemState & ODS_DISABLED) != 0, down = (d.itemState & ODS_SELECTED) != 0;
    const bool main = d.CtlID == IDC_INSTALL;
    const REAL move = down ? shadow : 0, x = 3 * s + move, y = 3 * s + move, r = width - 3 * s - shadow + move, b = height - 3 * s - shadow + move;
    const int seed = static_cast<int>(d.CtlID);
    if (!down) {
        GraphicsPath dark;
        handBox(dark, x + shadow, y + shadow, r + shadow, b + shadow, 9 * s, seed);
        SolidBrush brush(Color(150, 0, 0, 0));
        g.FillPath(&brush, &dark);
    }
    GraphicsPath face;
    handBox(face, x, y, r, b, 9 * s, seed);
    SolidBrush fill(off ? Color(52, 30, 32) : main ? Color(168, 28, 32) : Color(84, 14, 20));
    g.FillPath(&fill, &face);
    if (!off) {  // the upper half is lighter, as a flat area
        g.SetClip(&face);
        SolidBrush light(main ? Color(204, 48, 44) : Color(112, 22, 28));
        g.FillRectangle(&light, x, y, r - x, (b - y) * 0.42f);
        g.ResetClip();
    }
    Pen ink(kInk, 5 * s), gold(off ? Color(104, 78, 52) : (d.itemState & ODS_FOCUS) ? kGoldLight : kGold, 2.2f * s);
    ink.SetLineJoin(LineJoinRound);
    g.DrawPath(&ink, &face);
    g.DrawPath(&gold, &face);
    if ((d.itemState & ODS_FOCUS) && !(d.itemState & ODS_NOFOCUSRECT)) {
        GraphicsPath inner;
        handBox(inner, x + 5 * s, y + 5 * s, r - 5 * s, b - 5 * s, 6 * s, seed + 3);
        Pen mark(kGoldLight, s);
        mark.SetDashStyle(DashStyleDash);
        g.DrawPath(&mark, &inner);
    }
    write(g, caption(d.hwndItem), RectF(x, y, r - x, b - y), (d.CtlID == IDC_BROWSE ? 16 : 19) * s, off ? Color(140, 112, 88) : kGoldLight, true);
}

static void drawCheck(Graphics& g, const DRAWITEMSTRUCT& d, REAL width, REAL height) {
    const REAL s = static_cast<REAL>(g_scale), side = 17 * s, y = (height - side) / 2, x = 3 * s;
    const bool off = (d.itemState & ODS_DISABLED) != 0;
    GraphicsPath face;
    handBox(face, x, y, x + side, y + side, 3 * s, 5);
    SolidBrush paper(off ? Color(120, 100, 84) : kCream);
    g.FillPath(&paper, &face);
    Pen ink(kInk, 4 * s), gold(off ? Color(104, 78, 52) : kGold, 1.8f * s);
    g.DrawPath(&ink, &face);
    g.DrawPath(&gold, &face);
    if (g_scaling) {
        Pen mark(Color(168, 28, 32), 3.2f * s);
        mark.SetStartCap(LineCapRound);
        mark.SetEndCap(LineCapRound);
        const PointF p[] = {{x + 3.5f * s, y + 8 * s}, {x + 7.5f * s, y + 13 * s}, {x + 17 * s, y - 2 * s}};
        g.DrawCurve(&mark, p, 3, 0.25f);
    }
    write(g, caption(d.hwndItem), RectF(x + side + 8 * s, 0, width - side - 11 * s, height), 15 * s, off ? Color(150, 122, 96) : kCream, false);
    if ((d.itemState & ODS_FOCUS) && !(d.itemState & ODS_NOFOCUSRECT)) {
        Pen line(kGoldLight, s);
        line.SetDashStyle(DashStyleDash);
        g.DrawLine(&line, x + side + 10 * s, height - 2 * s, x + side + 215 * s, height - 2 * s);
    }
}

static void drawLink(Graphics& g, const DRAWITEMSTRUCT& d, REAL width, REAL height) {
    const REAL s = static_cast<REAL>(g_scale), y = height / 2 + 10 * s;
    const bool focus = (d.itemState & ODS_FOCUS) && !(d.itemState & ODS_NOFOCUSRECT);
    const Color color = focus || (d.itemState & ODS_SELECTED) ? kGoldLight : kGold;
    write(g, caption(d.hwndItem), RectF(0, 0, width, height), 14 * s, color, true);
    Pen line(color, s);
    if (focus) line.SetDashStyle(DashStyleDash);
    g.DrawLine(&line, width / 2 - 28 * s, y, width / 2 + 28 * s, y);
}

// The state of things, and while something is running a stretch of track that a small engine follows.
static void drawStatus(Graphics& g, REAL width, REAL height) {
    const REAL s = static_cast<REAL>(g_scale);
    if (g_percent < 0) {
        write(g, g_status, RectF(0, 0, width, height), 16 * s, kCream, false);
        return;
    }
    write(g, g_status, RectF(0, 0, width, 24 * s), 15 * s, kCream, false);
    const REAL y = height - 7 * s, end = width - 8 * s, at = 40 * s + (end - 40 * s) * g_percent / 100;
    for (int pass = 0; pass < 2; ++pass)
        for (REAL x = 2 * s; x < end; x += 9 * s) {
            Pen tie(pass ? (x < at ? kGold : Color(110, 70, 48)) : kInk, (pass ? 2.2f : 5) * s);
            g.DrawLine(&tie, x, y - 4 * s, x, y + 4 * s);
        }
    for (REAL side : {-1.8f * s, 1.8f * s}) {
        Pen dark(kInk, 3.2f * s), rail(Color(110, 70, 48), 1.4f * s), done(kGoldLight, 1.4f * s);
        g.DrawLine(&dark, 0.0f, y + side, end, y + side);
        g.DrawLine(&rail, 0.0f, y + side, end, y + side);
        g.DrawLine(&done, 0.0f, y + side, at, y + side);
    }
    const REAL x = at - 34 * s, top = y - 24 * s;
    const auto part = [&](REAL px, REAL py, REAL w, REAL h, Color c) {
        SolidBrush fill(c);
        Pen ink(kInk, 1.6f * s);
        g.FillRectangle(&fill, x + px * s, top + py * s, w * s, h * s);
        g.DrawRectangle(&ink, x + px * s, top + py * s, w * s, h * s);
    };
    part(1, 2, 11, 15, Color(38, 60, 66));
    part(-1, -1, 15, 3, Color(150, 30, 30));
    part(4, 4, 5, 5, Color(255, 190, 90));
    part(12, 7, 19, 10, Color(60, 92, 96));
    part(24, 0, 4, 7, Color(20, 32, 40));
    part(17, 4, 4, 3, kGold);
    part(0, 16, 33, 3, Color(150, 30, 30));
    for (REAL wheel : {2.0f, 12.0f, 22.0f}) {
        SolidBrush fill(Color(122, 26, 26));
        Pen ink(kInk, 1.8f * s), spoke(kGoldLight, 1.2f * s);
        g.FillEllipse(&fill, x + wheel * s, top + 15 * s, 9 * s, 9 * s);
        g.DrawEllipse(&ink, x + wheel * s, top + 15 * s, 9 * s, 9 * s);
        const REAL cx = x + (wheel + 4.5f) * s, cy = top + 19.5f * s, a = g_frame * 6.2832f / FRAMES;
        g.DrawLine(&spoke, cx - 3 * s * cosf(a), cy - 3 * s * sinf(a), cx + 3 * s * cosf(a), cy + 3 * s * sinf(a));
    }
}

static void paintItem(HWND w, const DRAWITEMSTRUCT& d) {
    const int width = d.rcItem.right, height = d.rcItem.bottom;
    HDC memory = CreateCompatibleDC(d.hDC);
    HBITMAP bitmap = CreateCompatibleBitmap(d.hDC, width, height);
    HGDIOBJ old = SelectObject(memory, bitmap);
    RECT place;
    GetWindowRect(d.hwndItem, &place);
    MapWindowPoints(nullptr, w, reinterpret_cast<POINT*>(&place), 2);
    paintPanel(memory, -place.left, -place.top);
    {
        Graphics g(memory);
        g.SetSmoothingMode(SmoothingModeAntiAlias);
        const REAL x = static_cast<REAL>(width), y = static_cast<REAL>(height);
        if (d.CtlID == IDC_STATUS) drawStatus(g, x, y);
        else if (d.CtlID == IDC_SCALING) drawCheck(g, d, x, y);
        else if (d.CtlID == IDC_AUTHOR) drawLink(g, d, x, y);
        else drawButton(g, d, x, y);
    }
    BitBlt(d.hDC, 0, 0, width, height, memory, 0, 0, SRCCOPY);
    SelectObject(memory, old);
    DeleteObject(bitmap);
    DeleteDC(memory);
}

static HFONT font(const wchar_t* name, int pixels) {
    return CreateFontW(-static_cast<int>(pixels * g_scale + 0.5), 0, 0, 0, FW_NORMAL, 0, 0, 0, DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, name);
}

static void arrange(HWND w) {
    HDC screen = GetDC(nullptr);
    g_scale = GetDeviceCaps(screen, LOGPIXELSX) / 96.0;
    ReleaseDC(nullptr, screen);
    RECT area;
    SystemParametersInfoW(SPI_GETWORKAREA, 0, &area, 0);
    const Box whole{R_WINDOW};
    const int frame = GetSystemMetrics(SM_CYCAPTION) + 24;
    g_scale = (std::min)({g_scale, (area.right - area.left - 24.0) / whole.w, (area.bottom - area.top - double(frame)) / whole.h});
    const Box b = scaled(whole);
    RECT r{0, 0, b.w, b.h};
    AdjustWindowRectEx(&r, static_cast<DWORD>(GetWindowLongW(w, GWL_STYLE)), FALSE, static_cast<DWORD>(GetWindowLongW(w, GWL_EXSTYLE)));
    const int cx = r.right - r.left, cy = r.bottom - r.top;
    SetWindowPos(w, nullptr, (area.left + area.right - cx) / 2, (area.top + area.bottom - cy) / 2, cx, cy, SWP_NOZORDER);
    const struct { int id; Box box; } places[] = {{IDC_FOLDER, {R_FOLDER}}, {IDC_BROWSE, {R_BROWSE}}, {IDC_SCALING, {R_SCALING}}, {IDC_STATUS, {R_STATUS}},
                                                 {IDC_INSTALL, {R_INSTALL}}, {IDC_REMOVE, {R_REMOVE}}, {IDC_AUTHOR, {R_AUTHOR}}, {IDCANCEL, {R_CLOSE}}};
    for (const auto& p : places) {
        const Box at = scaled(p.box);
        const int down = p.id == IDC_FOLDER ? scaled({0, 2, 0, 0}).y : 0;  // the path stands in the middle of its box
        MoveWindow(GetDlgItem(w, p.id), at.x, at.y + down, at.w, at.h - down, FALSE);
    }
}

static void setStatus(HWND w, const wstring& text) {
    g_status = text;
    SetDlgItemTextW(w, IDC_STATUS, text.c_str());  // for screen readers
    InvalidateRect(GetDlgItem(w, IDC_STATUS), nullptr, FALSE);
}

static void enable(HWND w, int id, bool on) {
    HWND item = GetDlgItem(w, id);
    if (!on && GetFocus() == item) SetFocus(GetDlgItem(w, IDC_FOLDER));
    EnableWindow(item, on);
}

static void showState(HWND w) {
    const bool idle = g_percent < 0;
    const bool ours = g_state == State::Installed || g_state == State::Partial || g_state == State::Other;
    SetDlgItemTextW(w, IDC_INSTALL, g_state == State::Installed || g_state == State::Partial ? L"修复(&I)" : g_state == State::Other ? L"更新(&I)" : L"安装汉化(&I)");
    enable(w, IDC_INSTALL, idle && (ours || g_state == State::Ready));
    enable(w, IDC_REMOVE, idle && g_state != State::NoGame && hasBackup(folder(w)));
    enable(w, IDC_SCALING, idle && g_canScale);
    enable(w, IDC_FOLDER, idle);
    enable(w, IDC_BROWSE, idle);
    enable(w, IDCANCEL, idle);
}

// Looks at the folder on another thread, since a slow disk may take a while. Only the last question counts.
static void look(HWND w) {
    const int question = ++g_question;
    const wstring game = folder(w);
    g_state = State::NoGame;
    g_canScale = false;
    setStatus(w, L"正在查看游戏目录……");
    showState(w);
    std::thread([w, question, game] {
        wstring file;
        const State s = inspect(game, g_payload, &file);
        {
            std::lock_guard<std::mutex> hold(g_lock);
            if (question != g_question) return;
            g_file = file;
        }
        PostMessageW(w, WM_LOOKED, question, static_cast<LPARAM>(s));
    }).detach();
}

static bool restartWithRights(HWND w, bool add) {
    wchar_t self[MAX_PATH * 2];
    GetModuleFileNameW(nullptr, self, MAX_PATH * 2);
    const wstring arguments = wstring(add ? L"/install" : L"/remove") + (g_scaling ? L" /scaling" : L" /noscaling") + L" \"" + folder(w) + L"\"";
    SHELLEXECUTEINFOW e{sizeof e};
    e.hwnd = w;
    e.lpVerb = L"runas";
    e.lpFile = self;
    e.lpParameters = arguments.c_str();
    e.nShow = SW_SHOWNORMAL;
    return ShellExecuteExW(&e) != FALSE;
}

static bool g_adding;

static void apply(HWND w, bool add) {
    if (g_percent >= 0) return;
    g_adding = add;
    g_percent = 0;
    setStatus(w, add ? L"正在安装" : L"正在还原");
    showState(w);
    const wstring game = folder(w);
    const bool scaling = g_scaling;
    std::thread([w, add, game, scaling] {
        const Progress progress = [w](int percent, const wchar_t* step) {
            {
                std::lock_guard<std::mutex> hold(g_lock);
                g_step = step;
            }
            PostMessageW(w, WM_PROGRESS, percent, 0);
        };
        auto r = std::make_unique<Result>(Result{false, {}});
        try {
            *r = add ? install(game, g_payload, progress) : uninstall(game, progress);
            if (add && r->ok && scaling != scalingFixed(game)) {
                // Note it first, so that the removal takes back only what was set here.
                if (scaling && !noteScaling(game)) r->text += L"。没能打开高分屏修正";
                else if (!fixScaling(game, scaling)) r->text += L"。没能改动高分屏修正";
            }
        } catch (const std::exception&) {
            *r = {false, L"内存不足，请关掉一些程序再试"};
        }
        PostMessageW(w, WM_FINISHED, 0, reinterpret_cast<LPARAM>(r.release()));
    }).detach();
}

static void finished(HWND w, const Result& r) {
    g_percent = -1;
    if (r.needsRights && !g_raised) {
        if (restartWithRights(w, g_adding)) { EndDialog(w, 0); return; }
        look(w);
        MessageBoxW(w, L"没有得到管理员权限，没有改动任何文件", kTitle, MB_ICONWARNING);
        return;
    }
    look(w);
    MessageBoxW(w, r.text.c_str(), kTitle, r.ok ? MB_ICONINFORMATION : MB_ICONWARNING);
}

static void browse(HWND w) {
    IFileOpenDialog* d = nullptr;
    if (FAILED(CoCreateInstance(CLSID_FileOpenDialog, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(&d)))) return;
    d->SetOptions(FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM);
    d->SetTitle(L"选择《最后的快车：黄金版》的安装目录");
    IShellItem* item = nullptr;
    wchar_t* path = nullptr;
    if (SUCCEEDED(d->Show(w)) && SUCCEEDED(d->GetResult(&item)) && SUCCEEDED(item->GetDisplayName(SIGDN_FILESYSPATH, &path)))
        SetDlgItemTextW(w, IDC_FOLDER, path);
    CoTaskMemFree(path);
    if (item) item->Release();
    d->Release();
}

static void openBlog(HWND w) {
    if (!g_raised) {
        ShellExecuteW(w, L"open", kBlog, nullptr, nullptr, SW_SHOWNORMAL);
        return;
    }
    // Explorer passes the address on, so that the browser does not get the rights of this program.
    wchar_t explorer[MAX_PATH + 16];
    GetWindowsDirectoryW(explorer, MAX_PATH);
    wcscat_s(explorer, L"\\explorer.exe");
    ShellExecuteW(w, L"open", explorer, kBlog, nullptr, SW_SHOWNORMAL);
}

static wstring g_start;  // the folder from the command line

static INT_PTR CALLBACK window(HWND w, UINT message, WPARAM wp, LPARAM lp) {
    switch (message) {
    case WM_INITDIALOG: {
        HICON icon = LoadIconW(GetModuleHandleW(nullptr), MAKEINTRESOURCEW(IDI_APP));
        SendMessageW(w, WM_SETICON, ICON_BIG, reinterpret_cast<LPARAM>(icon));
        SendMessageW(w, WM_SETICON, ICON_SMALL, reinterpret_cast<LPARAM>(icon));
        arrange(w);
        g_panel = picture(IDR_PANEL, scaled({R_WINDOW}));
        g_path = font(L"Microsoft YaHei UI", 14);
        SendDlgItemMessageW(w, IDC_FOLDER, WM_SETFONT, reinterpret_cast<WPARAM>(g_path), FALSE);
        SetDlgItemTextW(w, IDC_FOLDER, (g_start.empty() ? findGame() : g_start).c_str());
        KillTimer(w, TIMER_LOOK);
        look(w);
        BOOL animate = TRUE;
        SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, &animate, 0);
        g_moving = animate != FALSE;
        if (g_moving) SetTimer(w, TIMER_TRAIN, 110, nullptr);
        SetFocus(GetDlgItem(w, IDC_BROWSE));
        return FALSE;
    }
    case WM_ERASEBKGND: {
        HDC to = reinterpret_cast<HDC>(wp);
        paintScene(to, 0, 0);
        paintPanel(to, 0, 0);
        SetWindowLongPtrW(w, DWLP_MSGRESULT, 1);
        return TRUE;
    }
    case WM_TIMER:
        if (wp == TIMER_LOOK) {
            KillTimer(w, TIMER_LOOK);
            look(w);
        } else if (!IsIconic(w)) {
            g_frame = (g_frame + 1) % FRAMES;
            HDC to = GetDC(w);
            paintScene(to, 0, 0);
            ReleaseDC(w, to);
        }
        return TRUE;
    case WM_CTLCOLORSTATIC:  // the text box while it is locked
    case WM_CTLCOLOREDIT: {
        static HBRUSH paper = CreateSolidBrush(PAPER);
        SetTextColor(reinterpret_cast<HDC>(wp), message == WM_CTLCOLOREDIT ? RGB(18, 14, 22) : RGB(120, 100, 84));
        SetBkColor(reinterpret_cast<HDC>(wp), PAPER);
        return reinterpret_cast<INT_PTR>(paper);
    }
    case WM_SETCURSOR:
        if (reinterpret_cast<HWND>(wp) != GetDlgItem(w, IDC_AUTHOR)) break;
        SetCursor(LoadCursorW(nullptr, IDC_HAND));
        SetWindowLongPtrW(w, DWLP_MSGRESULT, TRUE);
        return TRUE;
    case WM_DRAWITEM:
        paintItem(w, *reinterpret_cast<const DRAWITEMSTRUCT*>(lp));
        return TRUE;
    case WM_LOOKED: {
        if (static_cast<int>(wp) != g_question) return TRUE;
        g_state = static_cast<State>(lp);
        wstring file;
        {
            std::lock_guard<std::mutex> hold(g_lock);
            file = g_file;
        }
        setStatus(w, describe(g_state, file));
        g_canScale = g_state != State::NoGame && g_state != State::Unsupported;
        if (!g_automatic) {
            HDC screen = GetDC(nullptr);
            const bool large = GetDeviceCaps(screen, LOGPIXELSX) > 96;
            ReleaseDC(nullptr, screen);
            // Ticked beforehand where the display is scaled, unless the translation is installed and it was left out.
            g_scaling = g_canScale && (scalingFixed(folder(w)) || (large && !hasBackup(folder(w))));
        }
        showState(w);
        InvalidateRect(GetDlgItem(w, IDC_SCALING), nullptr, FALSE);
        if (IsWindowEnabled(GetDlgItem(w, IDC_INSTALL)) && g_state != State::Installed) SetFocus(GetDlgItem(w, IDC_INSTALL));
        if (const int id = g_automatic) {
            g_automatic = 0;
            apply(w, id == IDC_INSTALL);
        }
        return TRUE;
    }
    case WM_PROGRESS:
        if (g_percent < 0) return TRUE;
        g_percent = static_cast<int>(wp);
        {
            std::lock_guard<std::mutex> hold(g_lock);
            if (g_status != g_step) g_status = g_step;
        }
        InvalidateRect(GetDlgItem(w, IDC_STATUS), nullptr, FALSE);
        return TRUE;
    case WM_FINISHED: {
        const std::unique_ptr<Result> r(reinterpret_cast<Result*>(lp));
        finished(w, *r);
        return TRUE;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case IDOK: {  // Enter presses the button that has the focus
            const int id = GetDlgCtrlID(GetFocus());
            if (id == IDC_BROWSE || id == IDC_INSTALL || id == IDC_REMOVE || id == IDC_SCALING || id == IDC_AUTHOR || id == IDCANCEL) SendMessageW(GetFocus(), BM_CLICK, 0, 0);
            return TRUE;
        }
        case IDC_FOLDER:
            if (HIWORD(wp) == EN_CHANGE) SetTimer(w, TIMER_LOOK, 300, nullptr);
            return TRUE;
        case IDC_BROWSE:
            browse(w);
            return TRUE;
        case IDC_AUTHOR:
            openBlog(w);
            return TRUE;
        case IDC_SCALING:
            g_scaling = !g_scaling;
            // With the translation in place the setting changes at once.
            if (g_state == State::Installed) {
                if (g_scaling) noteScaling(folder(w));
                if (!fixScaling(folder(w), g_scaling)) g_scaling = scalingFixed(folder(w));
            }
            InvalidateRect(GetDlgItem(w, IDC_SCALING), nullptr, FALSE);
            return TRUE;
        case IDC_INSTALL:
        case IDC_REMOVE:
            apply(w, LOWORD(wp) == IDC_INSTALL);
            return TRUE;
        case IDCANCEL:
            if (g_percent < 0) EndDialog(w, 0);  // not in the middle of writing
            return TRUE;
        }
        break;
    case WM_DESTROY:
        ++g_question;
        KillTimer(w, TIMER_TRAIN);
        DeleteObject(g_path);
        DeleteObject(g_panel);
        for (HBITMAP b : g_frames) DeleteObject(b);
        break;
    }
    return FALSE;
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE, PWSTR, int) {
    SetDllDirectoryW(L"");
    if (FAILED(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED))) return 1;
    int count = 0;
    wchar_t** arguments = CommandLineToArgvW(GetCommandLineW(), &count);
    for (int i = 1; arguments && i < count; ++i) {
        const wstring a = arguments[i];
        if (a == L"/install") g_automatic = IDC_INSTALL;
        else if (a == L"/remove") g_automatic = IDC_REMOVE;
        else if (a == L"/scaling") g_scaling = true;
        else if (a[0] != L'/') g_start = a;
    }
    LocalFree(arguments);
    g_raised = g_automatic != 0;
    const auto info = resource(IDR_INFO);
    if (!readPayload(std::string(info.begin(), info.end()), resource(IDR_CAB), g_payload)) return 1;
    ULONG_PTR drawing = 0;
    GdiplusStartupInput input;
    if (GdiplusStartup(&drawing, &input, nullptr) != Ok) return 1;
    auto face = resource(IDR_FONT);
    g_fonts = std::make_unique<PrivateFontCollection>();
    g_fonts->AddMemoryFont(face.data(), static_cast<int>(face.size()));
    DialogBoxParamW(instance, MAKEINTRESOURCEW(IDD_MAIN), nullptr, window, 0);
    g_fonts.reset();
    GdiplusShutdown(drawing);
    CoUninitialize();
    return 0;
}
