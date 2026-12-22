"""Write build/review/index.html: every picture the installed patch changes, the original on the
left and the patched one on the right, for checking by eye. Reads the installed game (the
originals from the extract in build/bg and the patch's backup folder), so run it after
install.py install. The pictures go beside the page in build/review/img; open
index.html in a browser.

    python tools/review_page.py --game "C:\\...\\LastExpress"
"""
import argparse
import html
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from tlecn import bgimages, common, newspaper  # noqa: E402

BACKUP = '_tle_zh_cn_backup'
MENUS = ['res/menus/main/title_select.png', 'res/menus/settings/title_options.png',
         'res/menus/ingame/title_bonus.png', 'res/menus/ingame/map-ipad.jpg', 'res/menus/ingame/map-iphone@2x.jpg',
         'res/menus/ingame/continue.png', 'res/menus/ingame/continue_off.png', 'res/menus/ingame/replay.png',
         'res/menus/ingame/replay_off.png', 'res/menus/ingame/quit.png', 'res/menus/ingame/quit_off.png']


OUT = common.BUILD_DIR / 'review'


def jpeg(img, name, q=90):
    import cv2
    cv2.imwrite(str(OUT / 'img' / f'{name}.jpg'), img, [cv2.IMWRITE_JPEG_QUALITY, q])
    return f'img/{name}.jpg'


def raw(data, name):
    (OUT / 'img' / name).write_bytes(data)
    return f'img/{name}'


def main():
    import cv2
    import numpy as np
    ap = argparse.ArgumentParser()
    ap.add_argument('--game', required=True)
    ap.add_argument('--round', default='', help='审阅轮次：换一个值，页面上的通过/不通过记录从空白开始')
    a = ap.parse_args()
    game = Path(a.game)
    (OUT / 'img').mkdir(parents=True, exist_ok=True)
    pages = bgimages.layout_pages()
    news = set(newspaper.images())
    groups = {'菜单与地图': [], '报纸': [], '书页、信件与文件': [], '日记': [], '结局日记': []}
    for name in MENUS:
        new = (game / name).read_bytes()
        old = (game / BACKUP / name).read_bytes()
        base = name.split('/')[-1]
        groups['菜单与地图'].append((base, '', raw(old, 'orig_' + base), raw(new, 'zh_' + base)))
    with zipfile.ZipFile(game / bgimages.BG_ZIP) as z:
        for entry in sorted(bgimages.changed_entries()):
            n = entry[3:-3]
            orig = cv2.imread(str(common.BUILD_DIR / 'bg' / 'EN' / f'{n}.png'))
            data = z.read(entry)
            new = cv2.imdecode(np.frombuffer(data[16:], np.uint8), cv2.IMREAD_COLOR)
            if orig is None or new is None or (orig.shape == new.shape and np.abs(orig.astype(int) - new).mean() < 0.5):
                continue
            what = pages.get(n, {}).get('what', '')
            if n in news:
                g = '报纸'
            elif n in bgimages.END_PAGES:
                g = '结局日记'
            elif n.startswith('rebjrn'):
                g = '日记'
            else:
                g = '书页、信件与文件'
            groups[g].append((n, what, jpeg(orig, 'orig_' + n), jpeg(new, 'zh_' + n)))
    nav, body = [], []
    ver = f'?v={a.round}' if a.round else ''
    rnd = f'（第 {a.round} 轮）' if a.round else ''
    key = f'tle-review-{a.round}' if a.round else 'tle-review'
    for g, items in groups.items():
        if not items:
            continue
        gid = f'g{len(nav)}'
        nav.append(f'<a href="#{gid}">{g}（{len(items)}）</a>')
        body.append(f'<h2 id="{gid}">{g}</h2>')
        for n, what, o, p in items:
            body.append(f'<section id="{html.escape(n)}"><h3>{html.escape(n)}'
                        f'<small>{html.escape(what)}</small></h3><div class="pair">'
                        f'<figure><img loading="lazy" src="{o}{ver}"><figcaption>原版</figcaption></figure>'
                        f'<figure><img loading="lazy" src="{p}{ver}"><figcaption>汉化版</figcaption></figure></div>'
                        f'<div class="verdict"><button class="ok">通过</button><button class="bad">不通过</button>'
                        f'<textarea placeholder="意见（选填）"></textarea></div></section>')
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>《最后的快车：黄金版》图片汉化对照</title>
<style>
body{{margin:0;font:15px/1.5 system-ui,"Microsoft YaHei",sans-serif;background:#1b1b1d;color:#ddd}}
header{{position:sticky;top:0;z-index:2;background:#111;padding:10px 16px;border-bottom:1px solid #333}}
header h1{{font-size:17px;margin:0 0 6px}}
header nav a{{color:#9cf;margin-right:14px;text-decoration:none}}
header label{{margin-left:8px;color:#aaa}}
main{{padding:8px 16px 40px}}
h2{{border-bottom:1px solid #444;padding-top:70px;margin-top:-50px}}
h3{{font-size:15px;margin:22px 0 6px}} h3 small{{color:#888;font-weight:normal;margin-left:10px}}
.pair{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}
figure{{margin:0;background:repeating-conic-gradient(#2a2a2c 0 25%,#222 0 50%) 0 0/16px 16px}}
img{{width:100%;height:auto;display:block;image-rendering:auto}}
body.pix img{{image-rendering:pixelated}}
figcaption{{font-size:12px;color:#999;padding:2px 4px;background:#1b1b1d}}
@media (max-width:700px){{.pair{{grid-template-columns:1fr}}}}
.verdict{{display:flex;gap:8px;align-items:flex-start;margin-top:6px}}
.verdict button{{padding:5px 14px;border:1px solid #555;background:#2a2a2c;color:#ddd;border-radius:4px;cursor:pointer;font:inherit}}
section.pass .ok{{background:#1f6f3a;border-color:#2e9a52;color:#fff}}
section.fail .bad{{background:#8a2525;border-color:#c33;color:#fff}}
section.pass h3::after{{content:" ✓ 通过";color:#5c5}} section.fail h3::after{{content:" ✗ 不通过";color:#e66}}
.verdict textarea{{flex:1;min-height:34px;background:#111;color:#ddd;border:1px solid #444;border-radius:4px;font:inherit;padding:5px;resize:vertical}}
#stat{{margin-left:8px;color:#ccc}} header button,header select{{font:inherit;margin-left:8px}}
body.only-todo section.pass,body.only-fail section.pass,body.only-fail section:not(.fail){{display:none}}
</style></head><body>
<header><h1>《最后的快车：黄金版》图片汉化对照{rnd}</h1><nav>{''.join(nav)}
<label><input type="checkbox" onchange="document.body.classList.toggle('pix',this.checked)">放大时不平滑</label></nav>
<div><span id="stat"></span><select id="show"><option value="">显示全部</option><option value="only-todo">只看未通过的</option><option value="only-fail">只看不通过</option></select>
<button id="export">导出审阅结果</button><button id="clear">清空全部</button></div></header>
<main>{''.join(body)}</main>
<script>
const KEY='{key}', st=JSON.parse(localStorage.getItem(KEY)||'{{}}');
const secs=[...document.querySelectorAll('main section')];
function save(){{localStorage.setItem(KEY,JSON.stringify(st));stat();}}
function paint(s){{const r=st[s.id]||{{}};s.classList.toggle('pass',r.v==='pass');s.classList.toggle('fail',r.v==='fail');}}
function stat(){{let p=0,f=0;secs.forEach(s=>{{const v=(st[s.id]||{{}}).v;if(v==='pass')p++;else if(v==='fail')f++;}});
 document.getElementById('stat').textContent=`共 ${{secs.length}} 张：通过 ${{p}}，不通过 ${{f}}，未审 ${{secs.length-p-f}}`;}}
secs.forEach(s=>{{const r=st[s.id]||{{}},t=s.querySelector('textarea');t.value=r.note||'';paint(s);
 const set=v=>{{st[s.id]=Object.assign(st[s.id]||{{}},{{v:(st[s.id]||{{}}).v===v?'':v}});paint(s);save();}};
 s.querySelector('.ok').onclick=()=>set('pass');s.querySelector('.bad').onclick=()=>set('fail');
 t.oninput=()=>{{st[s.id]=Object.assign(st[s.id]||{{}},{{note:t.value}});paint(s);save();}};}});
document.getElementById('show').onchange=e=>{{document.body.classList.remove('only-todo','only-fail');if(e.target.value)document.body.classList.add(e.target.value);}};
document.getElementById('export').onclick=()=>{{const out=secs.map(s=>({{image:s.id,verdict:(st[s.id]||{{}}).v||'',note:(st[s.id]||{{}}).note||''}})).filter(x=>x.verdict||x.note);
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(out,null,1)],{{type:'application/json'}}));a.download='{key}.json';a.click();}};
document.getElementById('clear').onclick=()=>{{if(confirm('清空全部审阅结果？')){{for(const k in st)delete st[k];save();secs.forEach(s=>{{paint(s);s.querySelector('textarea').value='';}});}}}};
stat();
</script></body></html>"""
    (OUT / 'index.html').write_text(doc, encoding='utf-8')
    print(f'{OUT / "index.html"}: {sum(len(v) for v in groups.values())} pictures')


if __name__ == '__main__':
    main()
