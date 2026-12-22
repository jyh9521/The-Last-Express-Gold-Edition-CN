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
    for g, items in groups.items():
        if not items:
            continue
        gid = f'g{len(nav)}'
        nav.append(f'<a href="#{gid}">{g}（{len(items)}）</a>')
        body.append(f'<h2 id="{gid}">{g}</h2>')
        for n, what, o, p in items:
            body.append(f'<section id="{html.escape(n)}"><h3>{html.escape(n)}'
                        f'<small>{html.escape(what)}</small></h3><div class="pair">'
                        f'<figure><img loading="lazy" src="{o}"><figcaption>原版</figcaption></figure>'
                        f'<figure><img loading="lazy" src="{p}"><figcaption>汉化版</figcaption></figure></div></section>')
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
</style></head><body>
<header><h1>《最后的快车：黄金版》图片汉化对照</h1><nav>{''.join(nav)}
<label><input type="checkbox" onchange="document.body.classList.toggle('pix',this.checked)">放大时不平滑</label></nav></header>
<main>{''.join(body)}</main></body></html>"""
    (OUT / 'index.html').write_text(doc, encoding='utf-8')
    print(f'{OUT / "index.html"}: {sum(len(v) for v in groups.values())} pictures')


if __name__ == '__main__':
    main()
