# -*- coding: utf-8 -*-
"""天猫竞店上新 → 市场分析报告（对齐 1.3天猫竞店上新监控 既有交付格式）。

用法:
  python gen_weekly_report.py <BASE> <OUTDIR> <WEEK_LABEL>
例:
  python gen_weekly_report.py tmall-run "<共享盘>/1.3天猫竞店上新监控/2026年10月第5周-2026年10月26日" "2026年10月第5周-2026年10月26日"

产出:
  OUTDIR/分析报告/天猫竞店上新市场分析报告-<WEEK>.{html,md}
  OUTDIR/分析报告/images/<商品ID>.jpg
  OUTDIR/原始数据/天猫竞店上新-<WEEK>.csv
  OUTDIR/过程记录/抓取进度.json

样式模板来自上批次的 _tmpl.css（同目录）；缺失时退化为内置精简样式。
"""
import csv
import glob
import json
import os
import re
import shutil
import sys
from datetime import datetime
from statistics import median

# ---------- 价格带（与上批次一致） ----------
BANDS = [
    ('<100', lambda p: p < 100),
    ('100-199', lambda p: 100 <= p < 200),
    ('200-299', lambda p: 200 <= p < 300),
    ('300-499', lambda p: 300 <= p < 500),
    ('500-799', lambda p: 500 <= p < 800),
    ('800-1199', lambda p: 800 <= p < 1200),
    ('1200-1999', lambda p: 1200 <= p < 2000),
    ('≥2000', lambda p: p >= 2000),
]


def band_of(p):
    for name, fn in BANDS:
        if fn(p):
            return name
    return '≥2000'


# ---------- 品类 / 材质 / 关键词（标题代理识别） ----------
CATS = [
    ('项链', ['项链', '锁骨链', '吊坠', '项圈', '毛衣链']),
    ('手链', ['手链', '手串', '手镯', '手环', '手绳']),
    ('耳饰', ['耳环', '耳钉', '耳夹', '耳饰', '耳线', '耳骨']),
    ('戒指', ['戒指', '指环', '尾戒', '戒圈']),
    ('胸针', ['胸针', '领针', '胸花']),
    ('发饰', ['发夹', '发簪', '发箍', '发抓', '发圈', '头饰']),
    ('围巾', ['围巾', '披肩', '围脖']),
    ('包袋', ['包', '手袋', '单肩', '斜挎', '手提包']),
    ('脚链', ['脚链', '脚踝']),
]

MATS = [
    ('足银/S925银', ['s925', '925银', 's999', '999银', '足银', '纯银', '泰银', '苗银', '藏银',
                    '银饰', '银镀', '925']),
    ('黄金/K金', ['黄金', '足金', 'k金', '18k', '14k', '9k', 'au750', '金珠']),
    ('珍珠', ['珍珠', '淡水珠', '海水珠', '巴洛克']),
    ('水晶/宝石', ['水晶', '宝石', '锆石', '钻石', '莫桑', '蓝宝石', '红宝石', '玉石', '翡翠', '和田玉', '玛瑙', '石榴石', '月光石']),
    ('钛钢/合金', ['钛钢', '合金', '不锈钢', '铜', '黄铜']),
    ('编织/绳结', ['编绳', '编织', '绳结', '红绳', '手绳']),
    ('珐琅/烤漆', ['珐琅', '烤漆', '滴釉', '冷珐琅']),
    ('锆石/水钻', ['水钻', '奥钻', '闪钻']),
]

# 风格 / 场景 / 营销词（预定义词表，输出到「热门元素」与「风格场景」）
STYLE = ['轻奢', '高级感', '极简', '复古', '国风', '中式', '法式', '甜美', '酷飒', '通勤',
         '日常', '百搭', '小众', '设计感', '原创', '手工', '古法', 'ins风', '美式', '日系',
         '甜酷', '优雅', '气质', '精致', '简约', '华丽', '个性', '潮']
SCENE = ['女友', '生日礼物', '情人节', '圣诞', '新年', '送礼', '伴娘', '婚礼', '订婚', '求婚',
         '闺蜜', '妈妈', '本命年', '日常佩戴', '叠戴', '通勤', '约会', '旅行', '写真', '年会']
PROMO = ['预售', '限时', '双11', '双十一', '现货', '新品', '爆款', '热卖', '包邮', '赠品',
         '定制', '联名', '同款', '专柜', '正品', '官方']


def cat_of(title):
    t = title.lower()
    for name, kws in CATS:
        if any(k in t for k in kws):
            return name
    return '其他'


def mats_of(title):
    t = title.lower()
    return [name for name, kws in MATS if any(k in t for k in kws)]


def hit_count(rows, words):
    out = []
    for w in words:
        c = sum(1 for r in rows if w.lower() in r['title'].lower())
        if c:
            out.append((w, c))
    return sorted(out, key=lambda x: -x[1])


# ---------- 数据装载 ----------
def load_tmall(base):
    rows, shops_meta = [], []
    for f in sorted(glob.glob(os.path.join(base, 'tm_new_*.json'))):
        try:
            d = json.load(open(f, encoding='utf-8'))
        except Exception:
            continue
        if str(d.get('platform', '')).lower() != 'tmall':
            continue
        items = d.get('items') or []
        shops_meta.append({
            'store': d.get('store'), 'count': len(items),
            'url': d.get('url'), 'sort': d.get('sort'),
            'fetched_at': d.get('fetched_at'), 'file': os.path.basename(f),
        })
        for it in items:
            p = ''
            raw = str(it.get('price') or '').strip()
            m = re.search(r'(\d+(?:\.\d+)?)', raw.replace(',', ''))
            if m:
                p = float(m.group(1))
            rows.append({
                'store': d.get('store'),
                'rank': it.get('rank'),
                'id': str(it.get('id') or ''),
                'title': (it.get('title') or '').strip(),
                'price': p,
                'price_raw': raw,
                'comments': str(it.get('comments') or '').strip(),
                'image': it.get('image') or '',
                'url': it.get('url') or '',
            })
    return rows, shops_meta


def brand_of(store):
    return re.sub(r'(旗舰店|专卖店|专营店|官方|自营|天猫|京东)$', '', str(store or '')).strip()


def esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
            .replace('"', '&quot;'))


def fmt_money(v):
    """价格一律取整展示，避免出现 ¥364.50 这类参差。"""
    return '¥%d' % round(v)


def fmt_int(v):
    """表格 / 摘要里的价格一律取整，避免出现 ¥364.50 这类参差。"""
    return '¥%d' % round(v)


# ---------- 分析 ----------
def analyze(rows, shops_meta):
    priced = [r for r in rows if isinstance(r['price'], float) and r['price'] > 0]
    prices = sorted(r['price'] for r in priced)
    med = median(prices) if prices else 0
    avg = (sum(prices) / len(prices)) if prices else 0

    bands = {name: 0 for name, _ in BANDS}
    for r in priced:
        bands[band_of(r['price'])] += 1

    cats, mats = {}, {}
    for r in rows:
        c = cat_of(r['title'])
        r['cat'] = c
        cats[c] = cats.get(c, 0) + 1
        ms = mats_of(r['title']) or ['未标注']
        r['mats'] = ms
        for m in ms:
            mats[m] = mats.get(m, 0) + 1

    board = []
    for sm in shops_meta:
        sub = [r for r in rows if r['store'] == sm['store']]
        if not sub:          # 本轮 0 条的店不进看板，只在摘要/口径里说明
            continue
        sp = sorted(r['price'] for r in sub if isinstance(r['price'], float) and r['price'] > 0)
        cc = {}
        for r in sub:
            cc[r['cat']] = cc.get(r['cat'], 0) + 1
        main_cat = max(cc.items(), key=lambda x: x[1])[0] if cc else '—'
        cmts = 0
        for r in sub:
            m = re.search(r'(\d+)', (r['comments'] or '').replace(',', ''))
            if m:
                cmts += int(m.group(1))
        board.append({
            'store': sm['store'], 'n': len(sub),
            'med': median(sp) if sp else 0, 'avg': (sum(sp) / len(sp)) if sp else 0,
            'lo': sp[0] if sp else 0, 'hi': sp[-1] if sp else 0,
            'cmts': cmts, 'cat': main_cat,
        })
    board.sort(key=lambda x: -x['med'])

    return {
        'rows': rows, 'shops_meta': shops_meta, 'priced': priced, 'prices': prices,
        'med': med, 'avg': avg, 'bands': bands, 'cats': cats, 'mats': mats,
        'board': board,
        'style': hit_count(rows, STYLE),
        'scene': hit_count(rows, SCENE),
        'promo': hit_count(rows, PROMO),
    }


# ---------- 决策建议（据实生成） ----------
def mats_named(a):
    """已识别出的材质（排除「未标注」），按频次降序。"""
    d = {k: v for k, v in a['mats'].items() if k != '未标注'}
    return sorted(d.items(), key=lambda x: -x[1])


def build_advice(a):
    rows, board = a['rows'], a['board']
    n = len(rows)
    mn = mats_named(a)
    top_mat = mn[0][0] if mn else '未标注'
    top_cat = max(a['cats'].items(), key=lambda x: x[1])[0] if a['cats'] else '—'
    top_band = max(a['bands'].items(), key=lambda x: x[1])
    style_top = a['style'][:3]
    scene_top = a['scene'][:3]
    lo_med = min((b['med'] for b in board if b['n']), default=0)
    hi_med = max((b['med'] for b in board if b['n']), default=0)
    out = []
    out.append('材质主线：<b>%s</b> 是本批标题出现频次最高的材质信号，建议新品开发在该材质上做工艺升级'
               '（珐琅/镶嵌/哑光亮面组合），而不是重新切材质赛道。' % top_mat)
    out.append('品类主线：<b>%s</b> 是本批上新最集中的品类，建议保持该品类上新密度，'
               '并用 1–2 个次品类做搭配连带。' % top_cat)
    pm = a['med']
    out.append('价格卡位：主力价格带为 <b>%s</b>（%d 条），中位价 %s。建议新品价格带围绕 <b>%s–%s</b> 布局，'
               '并保留 1–2 个高价款（≥%s）承担形象与毛利。'
               % (top_band[0], top_band[1], fmt_money(pm),
                  fmt_money(max(pm * 0.8, 0)), fmt_money(pm * 1.3), fmt_money(pm * 1.8)))
    if board:
        out.append('价格站位：本批中位价最高的店是 <b>%s</b>（%s），最低是 <b>%s</b>（%s），'
                   '可作为定价区间的上下界参考。'
                   % (board[0]['store'], fmt_money(board[0]['med']),
                      board[-1]['store'], fmt_money(board[-1]['med'])))
    if style_top:
        out.append('风格主线：%s 覆盖最广，说明竞店在该风格上已形成供给共识；'
                   '差异化应落到细节元素与命名体系，而非整体风格切换。'
                   % '、'.join('<b>%s</b>(%d)' % (w, c) for w, c in style_top))
    if scene_top:
        out.append('场景卖点：%s 是标题最常绑定的场景词，建议新品标题沿用同类场景锚点，'
                   '保证搜索词覆盖。' % '、'.join('<b>%s</b>(%d)' % (w, c) for w, c in scene_top))
    return out


# ---------- 渲染 ----------
def render_md(a, week, gen_at):
    rows, board = a['rows'], a['board']
    shops = a['shops_meta']
    n_shop_ok = sum(1 for s in shops if s['count'])
    L = []
    L.append('# 天猫竞店上新市场分析报告\n')
    L.append('- 批次：%s' % week)
    L.append('- 生成时间：%s' % gen_at)
    L.append('- 监控竞店：%d 家（其中 %d 家有上新，%d 家本轮 0 条）；样本：%d（全量，不做时间估算）；价格中位：%s'
             % (len(shops), n_shop_ok, len(shops) - n_shop_ok, len(rows), fmt_money(a['med'])))
    L.append('')
    L.append('## 一、执行摘要')
    L.append('- 本期监控 %d 家天猫竞店的「新品」排序列表，共采集 %d 条上新商品，其中 %d 条有明确价格'
             '（价格完整率 %.0f%%）。'
             % (len(shops), len(rows), len(a['priced']),
                (len(a['priced']) / len(rows) * 100) if rows else 0))
    L.append('- 新品价格中位数 %s，均值 %s；最集中的价格带是 %s 元（%d 条，占 %.1f%%）。'
             % (fmt_money(a['med']), fmt_money(a['avg']),
                max(a['bands'].items(), key=lambda x: x[1])[0],
                max(a['bands'].items(), key=lambda x: x[1])[1],
                (max(a['bands'].values()) / max(len(a['priced']), 1) * 100)))
    if board:
        k = min(3, max(1, len(board) // 2))   # 店铺少时取 2 家，避免上下界重叠
        L.append('- 价格带站位最靠上的 %d 家是 %s；最靠下的 %d 家是 %s，可作为定价区间的上下界。'
                 % (k, '、'.join('%s（中位 %s）' % (b['store'], fmt_int(b['med'])) for b in board[:k]),
                    k, '、'.join('%s（中位 %s）' % (b['store'], fmt_int(b['med'])) for b in board[-k:])))
    mn = mats_named(a)
    if mn:
        L.append('- 标题中最高频的材质信号是 %s（%d 条），最高频风格是 %s；'
                 '另有 %d 条标题未标注材质。'
                 % (mn[0][0], mn[0][1], a['style'][0][0] if a['style'] else '—',
                    a['mats'].get('未标注', 0)))
    L.append('')
    L.append('## 二、监控看板\n')
    L.append('| 店铺 | 新品数 | 中位价 | 均价 | 价格区间 | 累计评价数 | 主品类 |')
    L.append('|---|---:|---:|---:|---|---:|---|')
    for b in board:
        L.append('| %s | %d | %d | %d | %d–%d | %d | %s |'
                 % (b['store'], b['n'], round(b['med']), round(b['avg']),
                    round(b['lo']), round(b['hi']), b['cmts'], b['cat']))
    L.append('')
    L.append('## 三、价格带分布\n')
    L.append('| 价格带 | 数量 | 占比 |')
    L.append('|---|---:|---:|')
    tot = max(len(a['priced']), 1)
    for name, _ in BANDS:
        c = a['bands'][name]
        L.append('| %s | %d | %.1f%% |' % (name, c, c / tot * 100))
    L.append('')
    L.append('## 四、品类与材质赛道\n')
    L.append('**品类分布**：' + '、'.join('%s %d' % (k, v) for k, v in
                                    sorted(a['cats'].items(), key=lambda x: -x[1])))
    L.append('')
    L.append('**材质信号**：' + '、'.join('%s %d（%.1f%%）' % (k, v, v / len(rows) * 100)
                                     for k, v in mats_named(a))
             + ('；另有 %d 条标题未标注材质（多为购物金/活动链接类条目）。'
                % a['mats']['未标注'] if a['mats'].get('未标注') else ''))
    L.append('')
    L.append('## 五、标题关键词与热门元素\n')
    L.append('- 风格词：' + '、'.join('%s(%d)' % (w, c) for w, c in a['style'][:15]))
    L.append('- 场景词：' + '、'.join('%s(%d)' % (w, c) for w, c in a['scene'][:15]))
    L.append('- 营销词：' + '、'.join('%s(%d)' % (w, c) for w, c in a['promo'][:12]))
    L.append('')
    L.append('## 六、风格与场景趋势\n')
    for w, c in a['style'][:6]:
        L.append('- **%s**（%d 条）：竞店在该风格上供给密集，适合做系列化延展。' % (w, c))
    for w, c in a['scene'][:4]:
        L.append('- **%s**（%d 条）：高绑定场景，建议标题与详情页同步锚定。' % (w, c))
    L.append('')
    L.append('## 七、店铺上新结构\n')
    for b in board:
        L.append('- **%s**：上新 %d 条，中位价 %s，价格区间 %d–%d，主品类 %s。'
                 % (b['store'], b['n'], fmt_money(b['med']), round(b['lo']), round(b['hi']), b['cat']))
    L.append('')
    L.append('## 八、新品开发决策建议\n')
    for x in build_advice(a):
        L.append('- ' + x.replace('<b>', '').replace('</b>', ''))
    L.append('')
    L.append('## 九、商品案例筛选\n')
    L.append('- 全部 %d 条样本商品卡片见同目录 HTML 报告（可按店铺、品类、价格带筛选）。' % len(rows))
    L.append('')
    L.append('## 十、数据口径')
    L.append('- 来源：天猫店铺商品列表页「新品」排序（脚本自动切换 orderType=newOn_desc）；'
             '数据取自天猫监控流水线 `tmall-run` 本轮抓取的店铺结果。')
    L.append('- 样本范围：本轮抓到的全部天猫商品，全量使用，不做上架时间估算'
             '（天猫列表页不返回上架时间，按 ID 反推日期容易误判）。')
    L.append('- 价格：取列表页展示值（整数部分）；部分活动价可能带「优惠后」口径。')
    L.append('- **与上批次的口径差异**：上批次（10-19）记录的是「销量（付款人数）」，'
             '本批列表页未返回付款人数，改记录 **评价数**，店铺看板列相应为「累计评价数」，'
             '两者不可直接比较。')
    L.append('- 品类/材质为标题关键词代理识别，非平台类目字段，仅供趋势参考。')
    L.append('- 含少量店铺「购物金 / 活动链接」类条目（非实物商品），未做剔除，已在标签中保留原价。')
    L.append('')
    return '\n'.join(L)


CSS_FALLBACK = """
:root{--ink:#111827;--muted:#6b7280;--line:#e5e7eb;--bg:#f7f8fa;--card:#fff;
--brand:#c2410c;--brand2:#9a3412;--accent:#0f766e;--warn:#b45309;--soft:#fff7ed}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);line-height:1.7;font-size:14px}
.wrap{max-width:1180px;margin:0 auto;padding:32px 22px 80px}
section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:24px 26px;margin-top:20px}
section>h2{margin:0 0 6px;font-size:19px}
table{width:100%;border-collapse:collapse;font-size:13px;margin-top:8px}
th,td{padding:9px 10px;border-bottom:1px solid var(--line);text-align:left}
th{background:#fafafa}
.num{text-align:right}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px}
.pcard{border:1px solid var(--line);border-radius:12px;overflow:hidden;background:#fff}
.pcard .ph{aspect-ratio:1/1;background:#f3f4f6}
.pcard .ph img{width:100%;height:100%;object-fit:cover}
.pcard .pb{padding:10px 12px 12px}
.pcard .price{color:var(--brand);font-weight:700;font-size:15px}
.tagrow{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.chip{border:1px solid var(--line);background:#fafafa;border-radius:999px;padding:4px 11px;font-size:12.5px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px}
.kpi{border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.bar{height:8px;border-radius:99px;background:#f1f5f9;overflow:hidden}
.bar>i{display:block;height:100%;background:linear-gradient(90deg,#f59e0b,#c2410c)}
"""


def load_css(here):
    p = os.path.join(here, '_tmpl.css')
    if os.path.exists(p):
        return open(p, encoding='utf-8').read()
    return CSS_FALLBACK


def render_html(a, week, gen_at, css):
    rows, board = a['rows'], a['board']
    shops = a['shops_meta']
    n_ok = sum(1 for s in shops if s['count'])
    tot_p = max(len(a['priced']), 1)

    def kpi(k, v, small=''):
        return ('<div class="kpi"><div class="k">%s</div><div class="v">%s%s</div></div>'
                % (k, v, ('<small>%s</small>' % small) if small else ''))

    H = []
    H.append('<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">')
    H.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    H.append('<title>天猫竞店上新市场分析报告-%s</title><style>%s</style></head><body><div class="wrap">' % (esc(week), css))
    H.append('<header class="hero"><h1>天猫竞店上新市场分析报告</h1>')
    H.append('<div class="sub">采样批次：%s　|　报告生成：%s</div>' % (esc(week), gen_at))
    H.append('<div class="meta">'
             '<span>监控 %d 家（%d 家有上新）</span>'
             '<span>全量样本 · 不按上架时间估算</span>'
             '<span>新品样本 %d 条</span>'
             '<span>价格中位数 %s</span>'
             '<span>采集方式：内置浏览器 · 人工节奏</span></div></header>'
             % (len(shops), n_ok, len(rows), fmt_money(a['med'])))

    # 01 执行摘要
    top_band = max(a['bands'].items(), key=lambda x: x[1])
    H.append('<section><h2><span class="no">01</span>执行摘要</h2>')
    H.append('<p class="lead">基于本批竞店「新品」排序列表的结构化采样，给出可执行的开发判断。</p>')
    H.append('<div class="kpis">')
    H.append(kpi('监控竞店', len(shops), '家'))
    H.append(kpi('有上新店铺', n_ok, '家'))
    H.append(kpi('覆盖品类', len(a['cats']), '类'))
    H.append(kpi('新品样本', len(rows), '条'))
    H.append(kpi('价格中位数', fmt_money(a['med'])))
    H.append(kpi('均价', fmt_money(a['avg'])))
    H.append('</div>')
    H.append('<div class="insight" style="margin-top:16px">'
             '本批 %d 条样本，有价格 %d 条（完整率 %.0f%%）；最集中的价格带是 <b>%s</b>（%d 条，占 %.1f%%），'
             '中位价 <b>%s</b>、均价 <b>%s</b>。'
             '</div>' % (len(rows), len(a['priced']), len(a['priced']) / max(len(rows), 1) * 100,
                         top_band[0], top_band[1], top_band[1] / tot_p * 100,
                         fmt_money(a['med']), fmt_money(a['avg'])))
    H.append('</section>')

    # 02 监控看板
    H.append('<section><h2><span class="no">02</span>监控看板</h2>')
    H.append('<p class="lead">按价格中位数降序，呈现各竞店的上新规模与价格站位。</p>')
    H.append('<table><thead><tr><th>店铺</th><th class="num">新品数</th><th class="num">中位价</th>'
             '<th class="num">均价</th><th>价格区间</th><th class="num">累计评价数</th><th>主品类</th></tr></thead><tbody>')
    for b in board:
        H.append('<tr><td>%s</td><td class="num">%d</td><td class="num">%s</td><td class="num">%s</td>'
                 '<td>%s–%s</td><td class="num">%d</td><td>%s</td></tr>'
                 % (esc(b['store']), b['n'], fmt_money(b['med']), fmt_money(b['avg']),
                    fmt_money(b['lo']), fmt_money(b['hi']), b['cmts'], esc(b['cat'])))
    H.append('</tbody></table></section>')

    # 03 价格带分布
    H.append('<section><h2><span class="no">03</span>价格带分布</h2>')
    H.append('<p class="lead">判断竞店的价格卡位与空档，是新品定价的直接依据。</p>')
    H.append('<table><thead><tr><th>价格带（元）</th><th class="num">数量</th><th class="num">占比</th>'
             '<th>分布</th></tr></thead><tbody>')
    mx = max(a['bands'].values()) or 1
    for name, _ in BANDS:
        c = a['bands'][name]
        H.append('<tr><td>%s</td><td class="num">%d</td><td class="num">%.1f%%</td>'
                 '<td><div class="bar"><i style="width:%.0f%%"></i></div></td></tr>'
                 % (name, c, c / tot_p * 100, c / mx * 100))
    H.append('</tbody></table></section>')

    # 04 品类与材质赛道
    H.append('<section><h2><span class="no">04</span>品类与材质赛道</h2>')
    H.append('<p class="lead">从标题做代理识别，反映竞店在品类和材质上的供给重心。</p>')
    H.append('<div class="grid" style="grid-template-columns:1fr 1fr">')
    H.append('<div class="card"><h3>品类分布</h3><div class="tagrow">')
    for k, v in sorted(a['cats'].items(), key=lambda x: -x[1]):
        H.append('<span class="chip">%s <b>%d</b></span>' % (esc(k), v))
    H.append('</div></div>')
    H.append('<div class="card"><h3>材质信号</h3><div class="tagrow">')
    for k, v in mats_named(a):
        H.append('<span class="chip">%s <b>%d</b></span>' % (esc(k), v))
    H.append('</div>')
    if a['mats'].get('未标注'):
        H.append('<p class="note">另有 %d 条标题未标注材质（多为购物金 / 活动链接类条目）。</p>'
                 % a['mats']['未标注'])
    H.append('</div></div></div></section>')

    # 05 标题关键词与热门元素
    H.append('<section><h2><span class="no">05</span>标题关键词与热门元素</h2>')
    H.append('<p class="lead">标题词频反映竞店在搜索词上的共识，可直接复用为新品命名参考。</p>')
    for label, data in (('风格词', a['style'][:20]), ('场景词', a['scene'][:20]), ('营销词', a['promo'][:15])):
        if not data:
            continue
        H.append('<h3 style="font-size:14px;margin:16px 0 0">%s</h3><div class="tagrow">' % label)
        for w, c in data:
            H.append('<span class="chip">%s <b>%d</b></span>' % (esc(w), c))
        H.append('</div>')
    H.append('</section>')

    # 06 风格与场景趋势
    H.append('<section><h2><span class="no">06</span>风格与场景趋势</h2>')
    H.append('<ul class="clean">')
    for w, c in a['style'][:6]:
        H.append('<li><b>%s</b>（%d 条）：竞店在该风格上供给密集，适合做系列化延展。</li>' % (esc(w), c))
    for w, c in a['scene'][:5]:
        H.append('<li><b>%s</b>（%d 条）：高绑定场景，建议标题与详情页同步锚定。</li>' % (esc(w), c))
    H.append('</ul></section>')

    # 07 店铺上新结构
    H.append('<section><h2><span class="no">07</span>店铺上新结构</h2><ul class="clean">')
    for b in board:
        H.append('<li><b>%s</b>：上新 %d 条，中位价 %s，区间 %s–%s，主品类 %s。</li>'
                 % (esc(b['store']), b['n'], fmt_money(b['med']),
                    fmt_money(b['lo']), fmt_money(b['hi']), esc(b['cat'])))
    H.append('</ul></section>')

    # 08 决策建议
    H.append('<section><h2><span class="no">08</span>新品开发决策建议</h2>')
    for x in build_advice(a):
        H.append('<div class="insight">%s</div>' % x)
    H.append('</section>')

    # 09 商品案例筛选
    shop_list = sorted({r['store'] for r in rows})
    cat_list = sorted(a['cats'].keys())
    H.append('<section><h2><span class="no">09</span>商品案例筛选</h2>')
    H.append('<p class="lead">全部 %d 条样本商品，可按店铺、品类、价格区间筛选。</p>' % len(rows))
    H.append('<div class="filters">')
    H.append('<select id="fShop"><option value="">全部店铺</option>')
    for s in shop_list:
        H.append('<option value="%s">%s</option>' % (esc(s), esc(s)))
    H.append('</select><select id="fCat"><option value="">全部品类</option>')
    for c in cat_list:
        H.append('<option value="%s">%s</option>' % (esc(c), esc(c)))
    H.append('</select><select id="fBand"><option value="">全部价格带</option>')
    for name, _ in BANDS:
        H.append('<option value="%s">%s</option>' % (name, name))
    H.append('</select></div>')
    H.append('<div class="grid" id="pgrid">')
    for r in rows:
        bd = band_of(r['price']) if isinstance(r['price'], float) and r['price'] > 0 else '未标价'
        H.append('<div class="pcard" data-shop="%s" data-cat="%s" data-band="%s">'
                 '<div class="ph"><img loading="lazy" src="images/%s.jpg" alt=""></div>'
                 '<div class="pb"><div class="pt">%s</div>'
                 '<div class="pm"><span class="price">%s</span><span class="shop">%s</span></div>'
                 '<a href="%s" target="_blank">查看商品 →</a></div></div>'
                 % (esc(r['store']), esc(r['cat']), bd,
                    esc(r['id']), esc(r['title']),
                    (fmt_money(r['price']) if isinstance(r['price'], float) and r['price'] > 0 else '价格待补'),
                    esc(r['store']), esc(r['url'])))
    H.append('</div><p class="note" id="pempty" style="display:none">没有符合条件的商品</p></section>')

    H.append("""<script>
const cards=[...document.querySelectorAll('.pcard')];
function apply(){const s=fShop.value,c=fCat.value,b=fBand.value;let n=0;
cards.forEach(x=>{const ok=(!s||x.dataset.shop===s)&&(!c||x.dataset.cat===c)&&(!b||x.dataset.band===b);
x.style.display=ok?'':'none';if(ok)n++;});
document.getElementById('pempty').style.display=n?'none':'block';}
[fShop,fCat,fBand].forEach(e=>e.addEventListener('change',apply));
</script>""")

    # 10 数据口径
    H.append('<section><h2><span class="no">10</span>数据口径</h2><ul class="clean">')
    H.append('<li>数据来源：天猫店铺商品列表页的「新品」排序（脚本自动置 <code>orderType=newOn_desc</code>）。</li>')
    H.append('<li><b>样本范围：本轮抓到的全部天猫商品，全量使用，不做上架时间估算。</b>'
             '天猫列表页不返回上架时间，按商品 ID 反推日期容易误判。</li>')
    H.append('<li>价格：取列表页展示值（整数部分），部分活动价可能带「优惠后」口径。</li>')
    H.append('<li><b>与上批次的口径差异：</b>上批次记录「销量（付款人数）」，本批列表页未返回付款人数，'
             '改记录 <b>评价数</b>，看板列相应为「累计评价数」，两者不可直接比较。</li>')
    H.append('<li>品类 / 材质为标题关键词代理识别，非平台类目字段，仅供趋势参考。</li>')
    H.append('<li>含少量店铺「购物金 / 活动链接」类条目（非实物商品），未剔除。</li>')
    H.append('</ul></section>')
    H.append('<div class="foot">天猫竞店上新市场分析报告 · %s · 共 %d 条样本</div>' % (esc(week), len(rows)))
    H.append('</div></body></html>')
    return ''.join(H)


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else '.'
    out = sys.argv[2] if len(sys.argv) > 2 else './tmall_out'
    week = sys.argv[3] if len(sys.argv) > 3 else datetime.now().strftime('%Y年%m月第W周-%Y年%m月%d日')
    gen_at = datetime.now().strftime('%Y-%m-%d %H:%M')

    rows, shops_meta = load_tmall(base)
    if not rows:
        print('没有天猫数据，退出')
        return 1
    a = analyze(rows, shops_meta)

    d_rep = os.path.join(out, '分析报告')
    d_img = os.path.join(d_rep, 'images')
    d_raw = os.path.join(out, '原始数据')
    d_log = os.path.join(out, '过程记录')
    for d in (d_rep, d_img, d_raw, d_log):
        os.makedirs(d, exist_ok=True)

    # CSV
    csv_path = os.path.join(d_raw, '天猫竞店上新-%s.csv' % week)
    with open(csv_path, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['店铺名称', '排序位置', '商品ID', '商品标题', '价格', '价格原文',
                    '评价数', '评价数原文', '主图', '商品链接', '标签', '排序方式'])
        for r in rows:
            bd = band_of(r['price']) if isinstance(r['price'], float) and r['price'] > 0 else '未标价'
            tag = '%s / %s / %s' % (r['cat'], bd, brand_of(r['store']))
            w.writerow([r['store'], r['rank'], r['id'], r['title'],
                        (round(r['price'], 2) if isinstance(r['price'], float) else ''),
                        r['price_raw'],
                        (re.search(r'\d+', r['comments']).group(0) if re.search(r'\d+', r['comments']) else ''),
                        r['comments'], r['image'], r['url'], tag, '新品'])

    # 图片（从 BASE/images/tm_<id>.jpg 复制，按商品 ID 命名）
    src_img = os.path.join(base, 'images')
    ok_img, miss_img = 0, []
    for r in rows:
        s = os.path.join(src_img, 'tm_%s.jpg' % r['id'])
        if os.path.exists(s):
            shutil.copy2(s, os.path.join(d_img, '%s.jpg' % r['id']))
            ok_img += 1
        else:
            miss_img.append(r['id'])

    # md / html
    md = render_md(a, week, gen_at)
    open(os.path.join(d_rep, '天猫竞店上新市场分析报告-%s.md' % week), 'w', encoding='utf-8').write(md)
    html = render_html(a, week, gen_at, load_css(os.path.dirname(os.path.abspath(__file__))))
    open(os.path.join(d_rep, '天猫竞店上新市场分析报告-%s.html' % week), 'w', encoding='utf-8').write(html)

    # 过程记录
    prog = {
        'batch': week,
        'started_at': min((s.get('fetched_at') or gen_at) for s in shops_meta),
        'updated_at': gen_at,
        'shop_total': len(shops_meta),
        'shop_ok': sum(1 for s in shops_meta if s['count']),
        'row_total': len(rows),
        'image_copied': ok_img,
        'image_missing': miss_img,
        'source': 'competitor-new-product-monitor 本轮抓取（platform=tmall）',
        'shops': {},
    }
    for s in shops_meta:
        prog['shops'][s['store']] = [r for r in rows if r['store'] == s['store']]
    json.dump(prog, open(os.path.join(d_log, '抓取进度.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)

    print('店铺 %d 家（有上新 %d）| 样本 %d 条 | 有价格 %d | 图片 %d/%d'
          % (len(shops_meta), prog['shop_ok'], len(rows), len(a['priced']), ok_img, len(rows)))
    print('输出:', out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
