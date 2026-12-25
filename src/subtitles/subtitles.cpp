// Subtitle display for TheLastExpressSteam.exe build 911634, loaded into the executable as
// an extra section (see tools/tlecn/subhook.py and docs/TECHNICAL.md).
//
// The game shows the subtitles of one sound at a time, in one colour. This replaces the
// routine that picks that sound (0x4EFD30) and the routine that copies the text into the
// two on-screen labels (0x425D90, from 0x425DC0 on):
//   - up to MAX_ITEMS sounds are shown at once, each line in its own row;
//   - a line keeps its row for as long as it is shown;
//   - a line may start with a code unit 0xE000 + n, which selects colour n of the palette.
//
// No C runtime, no imports: everything is reached through fixed addresses of this build.

#include <intrin.h>

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;

extern "C" int _fltused = 0;

// the compiler may turn loops into calls to these
extern "C" void *memset(void *to, int value, unsigned int count);
extern "C" void *memcpy(void *to, const void *from, unsigned int count);
#pragma function(memset, memcpy)
extern "C" void *memset(void *to, int value, unsigned int count)
{
    volatile u8 *p = (u8 *)to;
    while (count--) *p++ = (u8)value;
    return to;
}
extern "C" void *memcpy(void *to, const void *from, unsigned int count)
{
    volatile u8 *p = (u8 *)to;
    const u8 *q = (const u8 *)from;
    while (count--) *p++ = *q++;
    return to;
}

// ---- the game's own structures -----------------------------------------------------------

struct Sound {            // an entry of the sound queue
    u32 flags;            // 0x40 has subtitles, 0x180 muted/closing, low 5 bits volume 0-16
    u8 pad0[0x1c];
    u32 time;             // +0x20 position, in the units of the cue times
    u8 pad1[0x28];
    u32 priority;         // +0x4c
};

struct Sub {              // the subtitle object of a sound, 0x1c bytes
    char name[12];        // "NAME.SBE"
    u32 status;           // 0x400: no file, or past the last cue
    Sound *sound;
    u16 *cur;
    Sub *next;
};

#define SUB_HEAD (*(Sub **)0x6EAC64)
#define GAME_FLAGS (*(u32 *)0x6EAB04)     // 0x8000 while a cutscene plays
#define CHAR_TABLE ((u8 *)0x6EAC68)       // 256 entries, two bytes apart

// libcocos2d functions, through the import table of the executable
typedef void *(__cdecl *CreateLabelFn)(const char *text, const char *font, float size);
typedef void *(__cdecl *DirectorFn)();
typedef float *(__thiscall *WinSizeFn)(void *director, float *out);
typedef void *(__thiscall *PointFn)(void *self, float x, float y);
typedef void (__thiscall *StrokeFn)(void *label, const u8 *color, float size, bool update);
typedef void (__thiscall *VoidPtrFn)(void *self, const void *arg);
#define IMPORT(type, address) (*(type *)(address))
#define CREATE_LABEL IMPORT(CreateLabelFn, 0x54C7E8)
#define SHARED_DIRECTOR IMPORT(DirectorFn, 0x54C8D0)
#define WIN_SIZE IMPORT(WinSizeFn, 0x54C43C)
#define MAKE_POINT IMPORT(PointFn, 0x54C8BC)
#define ENABLE_STROKE IMPORT(StrokeFn, 0x54C450)

// offsets used by the game's own code for the two labels (0x425AC0)
#define LAYER_LABEL_TOP 0x108
#define LAYER_LABEL_BOTTOM 0x10C
#define LAYER_FONT_SIZE 0x140
#define VT_SET_POSITION 0x48
#define VT_ADD_CHILD 0xC8
#define LABEL_COLOR_PART 0xE4      // first virtual: setColor(const ccColor3B &)
#define LABEL_STRING_PART 0x1B4    // first virtual: setString(const char *)

// ---- our own state ------------------------------------------------------------------------

enum { ROWS = 6, MAX_ITEMS = 3, CACHE = 4, MAX_CANDIDATES = 4, LINE_BYTES = 200,
       BUFFER_UNITS = 0x2200, MAX_SECTORS = 8 };

struct Entry {            // the cues of one sound, read once
    Sub *sub;
    Sound *sound;
    char name[12];
    u32 stamp;
    u16 data[BUFFER_UNITS];
};

struct Item {             // a cue on screen
    Entry *entry;
    int cue;
    int row;
    int lines;
};

struct Line {
    u32 color;            // 0x00BBGGRR
    char text[LINE_BYTES];
};

extern "C" {
// filled in by the build: colour n for the prefix 0xE000 + n; entry 0 is the game's own gold
__declspec(dllexport) u32 tle_palette[64] = {0x0033CCFF};
}

static Entry g_cache[CACHE];
static Item g_items[MAX_ITEMS];
static Line g_rows[ROWS];       // written by the game thread
static Line g_out[ROWS];        // handed over to the drawing thread
static volatile long g_lock;
static volatile long g_dirty;
static u32 g_stamp;

static void *g_known_label;     // top label the extra labels were made for
static void *g_extra[ROWS - 2];
static Line g_shown[ROWS];
static const char g_font[] = "res/TLEsansB.ttf";
static const char g_empty[] = "";

static void lock() { while (_InterlockedExchange(&g_lock, 1)) _mm_pause(); }
static void unlock() { _InterlockedExchange(&g_lock, 0); }

static bool same_text(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static void copy_line(Line *to, const Line *from)
{
    to->color = from->color;
    int i = 0;
    for (; i < LINE_BYTES - 1 && from->text[i]; i++) to->text[i] = from->text[i];
    to->text[i] = 0;
}

// ---- reading the cue file ------------------------------------------------------------------

// As the game does at 0x4EFB90: find the file by name, read all of it, close it.
static __declspec(naked) int __fastcall read_cues(Sub * /*ecx*/, void * /*edx*/)
{
    __asm {
        push esi
        push edi
        mov edi, edx
        mov eax, 0x4AA080
        call eax
        test eax, eax
        jz fail
        mov esi, eax
        movzx eax, word ptr [esi + 0x24]
        cmp eax, MAX_SECTORS
        jbe sized
        mov eax, MAX_SECTORS
    sized:
        push eax
        mov ecx, esi
        mov edx, edi
        mov eax, 0x4AAF40
        call eax
        add esp, 4
        movzx eax, word ptr [esi + 0x28]
        test al, 2
        jz done
        xor eax, 2
        mov word ptr [esi + 0x28], ax
        mov eax, dword ptr [esi + 0x2A]
        test eax, eax
        jz done
        push eax
        mov eax, 0x54C13C
        call dword ptr [eax]
        add esp, 4
        mov dword ptr [esi + 0x2A], 0
    done:
        mov eax, 1
        pop edi
        pop esi
        ret
    fail:
        xor eax, eax
        pop edi
        pop esi
        ret
    }
}

// Cue i of an entry, or 0 when the data ends early.
static u16 *cue_at(Entry *e, int index)
{
    u16 *p = e->data + 1;
    u16 *end = e->data + BUFFER_UNITS;
    for (int i = 0;; i++) {
        if (p + 4 > end) return 0;
        u16 *next = p + 4 + p[2] + p[3];
        if (next > end) return 0;
        if (i == index) return p;
        p = next;
    }
}

static void load(Entry *e, Sub *sub)
{
    e->sub = sub;
    e->sound = sub->sound;
    for (int i = 0; i < 12; i++) e->name[i] = sub->name[i];
    for (int i = 0; i < BUFFER_UNITS; i++) e->data[i] = 0;
    if (!read_cues(sub, e->data)) {
        e->data[0] = 0;
        return;
    }
    // a cue without an end time lasts until the next one starts (0x4EFC00)
    int count = e->data[0];
    for (int i = 0; i < count; i++) {
        u16 *p = cue_at(e, i);
        if (!p) { e->data[0] = (u16)i; break; }
        if (p[1] == 0) {
            u16 *next = cue_at(e, i + 1);
            if (next && i + 1 < count) p[1] = next[0];
        }
    }
}

// The cue that covers the sound's position, or -1. Marks the object finished past the last
// cue, as 0x4EFC70 does.
static int active_cue(Entry *e)
{
    u32 t = e->sound->time;
    int count = e->data[0];
    for (int i = 0; i < count; i++) {
        u16 *p = cue_at(e, i);
        if (!p) return -1;
        if (t >= p[1]) continue;
        if (t < p[0]) return -1;
        return (p[2] || p[3]) ? i : -1;
    }
    e->sub->status = 0x400;
    return -1;
}

// ---- text ----------------------------------------------------------------------------------

// One line of a cue as UTF-8. Returns the colour, or `inherit` when the line names none.
static u32 convert(const u16 *src, int count, char *dst, u32 inherit)
{
    u32 color = inherit;
    char *end = dst + LINE_BYTES - 4;
    for (int i = 0; i < count && dst < end; i++) {
        u32 c = src[i];
        if (c >= 0xE000 && c < 0xE040) {
            color = tle_palette[c - 0xE000];
            continue;
        }
        if (c < 0x100) {
            c = CHAR_TABLE[c * 2];      // the game's own table for the other languages
            if (!c) break;
        }
        if (c < 0x80) {
            *dst++ = (char)c;
        } else if (c < 0x800) {
            *dst++ = (char)(0xC0 | (c >> 6));
            *dst++ = (char)(0x80 | (c & 0x3F));
        } else {
            *dst++ = (char)(0xE0 | (c >> 12));
            *dst++ = (char)(0x80 | ((c >> 6) & 0x3F));
            *dst++ = (char)(0x80 | (c & 0x3F));
        }
    }
    *dst = 0;
    return color;
}

// ---- choosing what to show (game thread) ----------------------------------------------------

static bool eligible(Sub *sub)
{
    Sound *s = sub->sound;
    if (!s || (sub->status & 0x400)) return false;
    u32 f = s->flags;
    if (!(f & 0x40) || (f & 0x180) || s->time == 0 || (f & 0x1F) < 1) return false;
    if ((GAME_FLAGS & 0x8000) && s->priority < 0x5A) return false;
    return true;
}

static Entry *entry_of(Sub *sub)
{
    for (int i = 0; i < CACHE; i++)
        if (g_cache[i].sub == sub) return &g_cache[i];
    return 0;
}

static Item *item_of(Entry *e)
{
    for (int i = 0; i < MAX_ITEMS; i++)
        if (g_items[i].entry == e) return &g_items[i];
    return 0;
}

static bool row_free(int row)
{
    for (int i = 0; i < MAX_ITEMS; i++) {
        Item *it = &g_items[i];
        if (it->entry && row >= it->row && row < it->row + it->lines) return false;
    }
    return true;
}

static void fill_rows(Item *it)
{
    u16 *p = cue_at(it->entry, it->cue);
    Line top, bottom;
    top.color = convert(p + 4, p[2], top.text, tle_palette[0]);
    bottom.color = convert(p + 4 + p[2], p[3], bottom.text, top.color);
    if (it->lines == 2) {
        copy_line(&g_rows[it->row + 1], &top);
        copy_line(&g_rows[it->row], &bottom);
    } else {
        copy_line(&g_rows[it->row], top.text[0] ? &top : &bottom);
    }
}

extern "C" __declspec(dllexport) void __cdecl tle_tick()
{
    g_stamp++;

    // forget sounds that are gone: the object must still be in the list, with the same
    // sound and name (the memory may have been given to another sound since)
    for (int i = 0; i < CACHE; i++) {
        Entry *e = &g_cache[i];
        if (!e->sub) continue;
        bool alive = false;
        for (Sub *s = SUB_HEAD; s; s = s->next) {
            if (s != e->sub) continue;
            alive = s->sound == e->sound;
            for (int k = 0; k < 12 && alive; k++) alive = s->name[k] == e->name[k];
            break;
        }
        if (!alive) {
            Item *it = item_of(e);
            if (it) it->entry = 0;
            e->sub = 0;
        }
    }

    // the loudest, most important sounds; one already on screen gets the game's own bonus
    Sub *best[MAX_CANDIDATES];
    u32 score[MAX_CANDIDATES];
    int found = 0;
    for (Sub *s = SUB_HEAD; s; s = s->next) {
        if (!eligible(s)) continue;
        u32 sc = s->sound->priority + (s->sound->flags & 0x1F);
        Entry *e = entry_of(s);
        if (e && item_of(e)) sc += 4;
        int at = found;
        while (at > 0 && score[at - 1] < sc) at--;
        if (at >= MAX_CANDIDATES) continue;
        int last = found < MAX_CANDIDATES ? found : MAX_CANDIDATES - 1;
        for (int k = last; k > at; k--) { best[k] = best[k - 1]; score[k] = score[k - 1]; }
        best[at] = s;
        score[at] = sc;
        if (found < MAX_CANDIDATES) found++;
    }

    // drop what is over
    for (int i = 0; i < MAX_ITEMS; i++) {
        Item *it = &g_items[i];
        if (!it->entry) continue;
        bool keep = false;
        for (int k = 0; k < found; k++)
            if (best[k] == it->entry->sub) keep = true;
        if (keep) keep = active_cue(it->entry) == it->cue;
        if (!keep) it->entry = 0;
    }

    // add what starts
    for (int k = 0; k < found; k++) {
        Entry *e = entry_of(best[k]);
        if (!e) {
            // an unused entry, else the one not on screen that was needed longest ago
            for (int i = 0; i < CACHE; i++) {
                Entry *c = &g_cache[i];
                if (!c->sub) { e = c; break; }
                if (item_of(c)) continue;
                if (!e || c->stamp < e->stamp) e = c;
            }
            if (!e) continue;
            load(e, best[k]);
        }
        e->stamp = g_stamp;
        if (item_of(e)) continue;
        int cue = active_cue(e);
        if (cue < 0) continue;
        Item *slot = 0;
        for (int i = 0; i < MAX_ITEMS && !slot; i++)
            if (!g_items[i].entry) slot = &g_items[i];
        if (!slot) continue;
        u16 *p = cue_at(e, cue);
        int lines = (p[2] && p[3]) ? 2 : 1;
        for (int row = 0; row + lines <= ROWS; row++) {
            if (!row_free(row) || (lines == 2 && !row_free(row + 1))) continue;
            slot->entry = e;
            slot->cue = cue;
            slot->row = row;
            slot->lines = lines;
            break;
        }
    }

    // hand the rows over when they changed
    for (int i = 0; i < ROWS; i++) { g_rows[i].text[0] = 0; g_rows[i].color = tle_palette[0]; }
    for (int i = 0; i < MAX_ITEMS; i++)
        if (g_items[i].entry) fill_rows(&g_items[i]);
    bool changed = false;
    for (int i = 0; i < ROWS && !changed; i++)
        changed = g_rows[i].color != g_out[i].color || !same_text(g_rows[i].text, g_out[i].text);
    if (changed) {
        lock();
        for (int i = 0; i < ROWS; i++) copy_line(&g_out[i], &g_rows[i]);
        g_dirty = 1;
        unlock();
    }
}

// ---- drawing (cocos2d thread) ----------------------------------------------------------------

static void set_position(void *label, float x, float y)
{
    float point[4];
    void *p = MAKE_POINT(point, x, y);
    VoidPtrFn fn = *(VoidPtrFn *)(*(u8 **)label + VT_SET_POSITION);
    fn(label, p);
}

static void set_color(void *label, u32 color)
{
    u8 c[4] = {(u8)color, (u8)(color >> 8), (u8)(color >> 16), 0};
    void *part = (u8 *)label + LABEL_COLOR_PART;
    (**(VoidPtrFn **)part)(part, c);
}

static void set_string(void *label, const char *text)
{
    void *part = (u8 *)label + LABEL_STRING_PART;
    (**(VoidPtrFn **)part)(part, text);
}

// Called from the layer's set-up (0x425B11) in place of the instruction that cleared its
// "text changed" flag: the labels of an earlier game are gone, so the extra ones are too.
extern "C" __declspec(dllexport) __declspec(naked) void tle_reset()
{
    __asm {
        mov byte ptr [ebx + 0x144], 0
        mov dword ptr [g_known_label], 0
        ret
    }
}

// Called from the layer's scheduled update in place of the code at 0x425DC0.
extern "C" __declspec(dllexport) void __fastcall tle_draw(void *layer)
{
    void *top = *(void **)((u8 *)layer + LAYER_LABEL_TOP);
    void *bottom = *(void **)((u8 *)layer + LAYER_LABEL_BOTTOM);
    if (!top || !bottom) return;

    bool fresh = top != g_known_label;
    if (fresh) {
        // the layer was set up (again): make the extra rows the way 0x425AC0 makes its two
        static const u8 black[4] = {0, 0, 0, 0};
        float size = (float)*(int *)((u8 *)layer + LAYER_FONT_SIZE);
        for (int i = 0; i < ROWS - 2; i++) {
            void *label = CREATE_LABEL(g_empty, g_font, size);
            g_extra[i] = label;
            if (!label) continue;
            set_color(label, tle_palette[0]);
            ENABLE_STROKE(label, black, 2.0f, true);
            VoidPtrFn add = *(VoidPtrFn *)(*(u8 **)layer + VT_ADD_CHILD);
            add(layer, label);
        }
        g_known_label = top;
        for (int i = 0; i < ROWS; i++) { g_shown[i].text[0] = 0; g_shown[i].color = tle_palette[0]; }
    }
    if (!g_dirty && !fresh) return;

    Line now[ROWS];
    lock();
    for (int i = 0; i < ROWS; i++) copy_line(&now[i], &g_out[i]);
    g_dirty = 0;
    unlock();

    float size[2];
    float *win = WIN_SIZE(SHARED_DIRECTOR(), size);
    float x = win[0] * 0.5f;
    float base = win[1] / 5.0f;         // the game's bottom line
    float step = win[1] * 0.05f;        // its top line is this much higher
    for (int i = 0; i < ROWS; i++) {
        void *label = i == 0 ? bottom : i == 1 ? top : g_extra[i - 2];
        if (!label) continue;
        if (fresh) set_position(label, x, base + step * (float)i);
        if (fresh || now[i].color != g_shown[i].color) set_color(label, now[i].color);
        if (fresh || !same_text(now[i].text, g_shown[i].text)) set_string(label, now[i].text);
        copy_line(&g_shown[i], &now[i]);
    }
}
