# -*- coding: utf-8 -*-
"""变动对比：与上一轮比（新增 / 下架 / 涨价 / 降价），并与累积「已见库」比（历史首见 = 真新品）。

用法
----
    python compare_new.py [BASE] [--min-pct 1.0] [--against YYYY-MM-DD] [--no-seen-update]

默认 BASE = jd-baseline。无上一轮数据时提示跳过（首次抓取仅建档）。

两个口径，别混用
----------------
- **单轮口径**（added / removed / up / down）：只跟 `prev/` 比。适合盯价格与短期动销。
  注意它的「新增」里会混进「上上轮在、上轮掉、这轮又回来」的老商品 —— 那不是新品。
- **历史口径**（first_seen）：跟累积已见库 `seen/index.json` 比，只认从来没出现过的商品。
  这才是「新品监控」要的信号。首次启用时会用 `prev/` 与 `history/*/` 里的已有轮次播种，
  避免把全部商品一次性误判成「真新品」。

本次改进
--------
1. URL 归一化匹配：按平台稳定商品 ID 匹配，剥离活动/追踪参数。京东换活动链接、天猫带不同
   query 是常见现象，旧版按完整 URL 精确匹配会误判成「下架 + 新增」
2. 涨跌阈值：幅度小于 --min-pct 的变动忽略（默认 1%），过滤掉一分钱级别的噪音
3. 变动数据落盘：额外输出 `变动数据.json`，供看板给卡片打变动角标
4. 历史归档：结果归档到 BASE/history/{日期}/，保留多轮轨迹，便于回溯
5. **累积已见库**：`seen/index.json` 记录每个商品首次/最近出现时间与出现轮次，
   产出 `first_seen`（真新品）维度；看板据此区分「真新品」与「新上架（较上轮）」
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
from datetime import datetime

TODAY = datetime.now().strftime('%Y-%m-%d')


def norm_path(p):
    """兼容 Git Bash 风格路径：/c/Users/xxx → C:/Users/xxx（Windows Python 不认前者）。"""
    if p and re.match(r'^/[a-zA-Z]/', p):
        return p[1].upper() + ':' + p[2:]
    return p


def norm_url(u):
    """归一化商品 URL 为平台内的稳定 key。

    与 gen_dashboard.py 中的同名函数保持一致，两边必须同步修改。
    优先级：query 里的 id（天猫/淘宝） > 路径里的数字 ID（京东） > 去 query 的裸路径。
    """
    if not u:
        return u
    u = u.split('#')[0]
    match = re.search(r'[?&]id=(\d+)', u)
    if match:
        return 'id:%s' % match.group(1)
    match = re.search(r'item\.jd\.com/(\d+)', u) or re.search(r'/(\d{6,})\.html', u)
    if match:
        return 'jd:%s' % match.group(1)
    return u.split('?')[0].rstrip('/').lower()


def load(files):
    """把多份 JSON 读成 {归一化key: item}，同 key 只保留第一条。"""
    out = {}
    for f in files:
        with open(f, encoding='utf-8') as fh:
            data = json.load(fh)
        for it in data.get('items', []):
            url = it.get('url', '')
            if not url:
                continue
            key = norm_url(url)
            if key in out:
                continue
            out[key] = {**it, 'store': data.get('store', it.get('store', '')), '_key': key}
    return out


def seen_path(base):
    return os.path.join(base, 'seen', 'index.json')


def load_seen(path):
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def absorb(seeded, files, stamp):
    """把**一轮**数据合并进已见库：同 key 累加出现轮次，收敛首次/最近出现时间。

    files 必须是同一轮的全部文件；跨文件同 key 只算一次，否则 n（出现轮次）会虚高。
    """
    done = set()
    for f in files:
        try:
            with open(f, encoding='utf-8') as fh:
                data = json.load(fh)
        except Exception:
            continue
        store = data.get('store', '')
        for it in data.get('items', []):
            k = norm_url(it.get('url', ''))
            if not k or k in done:
                continue
            done.add(k)
            e = seeded.get(k)
            if e is None:
                seeded[k] = {'first': stamp, 'last': stamp, 'n': 1,
                             'title': it.get('title', ''), 'price': it.get('price'),
                             'store': store}
            else:
                e['n'] = int(e.get('n', 0)) + 1
                if stamp and (not e.get('last') or stamp > e['last']):
                    e['last'] = stamp
                if stamp and (not e.get('first') or stamp < e['first']):
                    e['first'] = stamp
                e['title'] = it.get('title', e.get('title', ''))
                e['price'] = it.get('price', e.get('price'))
                e['store'] = store
    return seeded


def seed_seen(base, prev_dir, stamp_fallback=TODAY):
    """首次启用已见库时，用已有历史轮次播种。

    不这么做的话，第一次跑会把当轮全部商品都算成「历史首见」，数字虚高且没意义。
    """
    seeded = {}
    hist_root = os.path.join(base, 'history')
    dirs = []
    if os.path.isdir(hist_root):
        dirs += sorted(d for d in glob.glob(os.path.join(hist_root, '*')) if os.path.isdir(d))
    known = {os.path.abspath(d) for d in dirs}
    if os.path.isdir(prev_dir) and os.path.abspath(prev_dir) not in known:
        dirs.append(prev_dir)

    for d in dirs:
        files_ = sorted(glob.glob(os.path.join(d, 'jd_new_*.json')))
        if not files_:
            continue
        name = os.path.basename(d.rstrip(os.sep))
        # 跳过「本轮自己的归档」：history/{今天}/ 是上一环节刚存的本轮数据，
        # 拿它播种会把本轮商品全部算成已见，真新品恒为 0。
        if name == TODAY:
            continue
        if re.match(r'^\d{4}-\d{2}-\d{2}$', name):
            stamp = name
        else:
            # 目录名不带日期（如 prev/）：用文件修改时间兜底。
            # 归档用的是 copy2 / mv，会保留原 mtime，所以这里拿到的通常是那一轮的真实日期。
            try:
                stamp = datetime.fromtimestamp(
                    max(os.path.getmtime(f) for f in files_)).strftime('%Y-%m-%d')
            except Exception:
                stamp = stamp_fallback
        absorb(seeded, files_, stamp)
    return seeded


def save_seen(path, seen):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(seen, fh, ensure_ascii=False, indent=1, sort_keys=True)


def money_cell(price):
    if isinstance(price, (int, float)) and price:
        return '¥%g' % price
    return '- '


def main():
    ap = argparse.ArgumentParser(description='竞品新品变动对比')
    ap.add_argument('base', nargs='?', default='jd-baseline', help='数据目录（默认 jd-baseline）')
    ap.add_argument('--min-pct', type=float, default=1.0, help='涨跌幅度阈值（%%），低于该值忽略，默认 1.0')
    ap.add_argument('--against', default='', help='对比指定历史目录（BASE/history/{日期}），默认用 BASE/prev/')
    ap.add_argument('--no-seen-update', action='store_true',
                    help='只读不写：不更新 seen/index.json（用于试跑核对）')
    args = ap.parse_args()

    base = norm_path(args.base)
    if args.against:
        prev_dir = os.path.join(base, 'history', args.against)
    else:
        prev_dir = os.path.join(base, 'prev')

    prev_files = sorted(glob.glob(os.path.join(prev_dir, 'jd_new_*.json')))
    new_files = sorted(glob.glob(os.path.join(base, 'jd_new_*.json')))

    if not prev_files:
        if not new_files:
            print('未找到本轮数据（%s/jd_new_*.json），无法对比。' % base)
            return 1
        # 首轮：自动把当前数据建档为下一轮的对比基线
        os.makedirs(prev_dir, exist_ok=True)
        copied = 0
        for f in new_files:
            shutil.copy2(f, os.path.join(prev_dir, os.path.basename(f)))
            copied += 1
        print('首轮抓取：已把 %d 个数据文件建档到 %s，作为下一轮对比基线。' % (copied, prev_dir))
        # 同步用本轮数据播种已见库，下一轮才能正确识别「真新品」
        sp0 = seen_path(base)
        if not load_seen(sp0):
            save_seen(sp0, seed_seen(base, prev_dir))
            print('已见库已建档：%s' % os.path.abspath(sp0))
        return 0
    if not new_files:
        print('未找到本轮数据（%s/jd_new_*.json），无法对比。' % base)
        return 1

    prev, new = load(prev_files), load(new_files)

    # ---- 累积已见库：只有「从来没出现过」的商品才算真新品 ----
    sp = seen_path(base)
    seen = load_seen(sp)
    seeded = False
    if not seen:
        seen = seed_seen(base, prev_dir)
        seeded = bool(seen)
    # 必须先算 first_seen，再回写已见库，否则本轮新品会被自己吃掉
    first_seen = [v for k, v in new.items() if k not in seen]
    first_seen.sort(key=lambda x: (x['store'], x.get('title', '')))
    if not args.no_seen_update:
        absorb(seen, new_files, TODAY)
        save_seen(sp, seen)

    added = [v for k, v in new.items() if k not in prev]
    removed = [v for k, v in prev.items() if k not in new]

    price_changes = []
    for key, cur in new.items():
        old = prev.get(key)
        if not old:
            continue
        np_, op_ = cur.get('price'), old.get('price')
        if not (isinstance(np_, (int, float)) and np_):
            continue
        if not (isinstance(op_, (int, float)) and op_):
            continue
        if np_ == op_:
            continue
        pct = (np_ - op_) / op_ * 100
        if abs(pct) < args.min_pct:
            continue
        price_changes.append({'title': cur.get('title', ''), 'store': cur['store'],
                              'url': cur.get('url', ''), 'old': op_, 'new': np_,
                              'pct': pct, 'up': np_ > op_, '_key': key})

    price_changes.sort(key=lambda x: -abs(x['pct']))
    up = [c for c in price_changes if c['up']]
    down = [c for c in price_changes if not c['up']]

    lines = ['# 竞品新品变动对比（%s）' % TODAY, '']
    lines.append('- 对比基准：`%s`' % os.path.relpath(prev_dir, base).replace(os.sep, '/'))
    lines.append('- 本轮商品：**%d** 件 | 上轮商品：**%d** 件' % (len(new), len(prev)))
    lines.append('- **真新品（历史首见）：%d 件**' % len(first_seen))
    lines.append('- 新增上架（较上轮）：**%d** 件' % len(added))
    lines.append('- 下架/消失：**%d** 件' % len(removed))
    lines.append('- 涨价：**%d** 件 | 降价：**%d** 件（阈值 %g%%，低于该幅度不列）' % (len(up), len(down), args.min_pct))
    lines.append('- 已见库：累计 **%d** 个商品**（%s）'
                 % (len(seen), '首次播种自已有历史轮次' if seeded else '沿用上轮记录'))
    lines.append('')
    lines.append('> 口径说明：**真新品** = 从没在任何一轮出现过；**新增上架（较上轮）** = 只是不在上一轮里，')
    lines.append('> 其中包含「掉了一轮又回来」的老商品。盯新品看前者，盯短期波动看后者。')
    lines.append('')

    def table(rows, kind):
        if not rows:
            return []
        items = ['## %s（%d）' % (kind, len(rows)), '',
                 '| 商品 | 店铺 | 原价→现价 | 幅度 | 链接 |', '|---|---|---|---|---|']
        for r in rows[:50]:
            title = r.get('title', '')
            shown = title[:38] + ('…' if len(title) > 38 else '')
            old, new_ = r.get('old'), r.get('new')
            if old and new_:
                price = '%s→%s' % (money_cell(old), money_cell(new_))
                pct = '%s%.1f%%' % ('+' if r.get('up') else '', r.get('pct', 0))
            elif new_:
                price, pct = '现价 %s' % money_cell(new_), '-'
            elif old:
                price, pct = '原价 %s' % money_cell(old), '-'
            else:
                price, pct = '-', '-'
            items.append('| %s | %s | %s | %s | [查看](%s) |'
                         % (shown, r.get('store', ''), price, pct, r.get('url', '')))
        items.append('')
        return items

    lines += table([{'title': a.get('title', ''), 'store': a['store'], 'url': a.get('url', ''),
                     'new': a.get('price')} for a in first_seen], '真新品（历史首见）')
    lines += table([{'title': a.get('title', ''), 'store': a['store'], 'url': a.get('url', ''),
                     'new': a.get('price')} for a in added], '新增上架（较上轮）')
    lines += table([{'title': r.get('title', ''), 'store': r['store'], 'url': r.get('url', ''),
                     'old': r.get('price')} for r in removed], '下架/消失')
    lines += table(up, '涨价')
    lines += table(down, '降价')

    out_md = os.path.join(base, '变动对比-%s.md' % TODAY)
    with open(out_md, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines))

    # 变动数据落盘，供看板打角标
    delta = {
        'date': TODAY,
        'base': os.path.relpath(prev_dir, base).replace(os.sep, '/'),
        'first_seen': [v['_key'] for v in first_seen],
        'added': [v['_key'] for v in added],
        'removed': [v['_key'] for v in removed],
        'up': {c['_key']: round(c['pct'], 2) for c in up},
        'down': {c['_key']: round(c['pct'], 2) for c in down},
    }
    out_json = os.path.join(base, '变动数据.json')
    with open(out_json, 'w', encoding='utf-8') as fh:
        json.dump(delta, fh, ensure_ascii=False, indent=2)

    # 历史归档（保留多轮轨迹）
    try:
        hist_dir = os.path.join(base, 'history', TODAY)
        os.makedirs(hist_dir, exist_ok=True)
        for f in new_files:
            shutil.copy2(f, hist_dir)
        shutil.copy2(out_md, hist_dir)
    except Exception as exc:
        print('提示：历史归档失败（不影响主流程）：%s' % exc)

    print('对比完成：真新品 %d / 新增(较上轮) %d / 下架 %d / 涨价 %d / 降价 %d'
          % (len(first_seen), len(added), len(removed), len(up), len(down)))
    print('已见库: %s（%d 个商品%s）'
          % (os.path.abspath(sp), len(seen), '，本次播种' if seeded else ''))
    print('输出:', os.path.abspath(out_md))
    print('变动数据:', os.path.abspath(out_json))
    return 0


if __name__ == '__main__':
    sys.exit(main())
