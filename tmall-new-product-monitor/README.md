# 天猫新品监控

盯天猫 / 淘宝竞店上新的自动化流水线：**抓取 → 图片 → 变动对比 → 瀑布流看板 → 周度市场分析报告**。

用 bsk（BrowserSkill）驱动你日常那个**已登录的浏览器**去抓，天然带登录态，
不会被无头浏览器的风控拦死，也能看到需要登录才显示的价格。

> 配套技能：**京东新品监控**（`competitor-new-product-monitor`）只管京东 mall.jd.com。
> 两个技能的数据目录、店铺清单、已见库完全独立，互不干扰。

## 能拿到什么

| 产出 | 说明 |
| --- | --- |
| `天猫竞店新品瀑布流看板-{日期}.html` | 花瓣网式瀑布流，带品牌导航 / 搜索 / 价格排序 / 变动角标 / 放大看图 / 下载 CSV |
| `变动对比-{日期}.md` | 新品、新增、下架、涨价、降价清单 |
| `新品全量明细.csv` | 全量明细，可直接进 Excel |
| 周度市场分析报告（可选） | HTML + md + 图片 + CSV，10 节结构，对齐共享盘 1.3 交付格式 |

关键口径：**「新品」= 历史首见**（跟累积已见库比），不是「较上轮新增」——
后者会把「掉了一轮又回来」的老商品也算成新品，产生假新品噪音。

## 前置条件

1. `bsk` CLI 可用（`bsk --version`）
2. Chrome / Edge 装了 BrowserSkill 扩展并连接
3. 普通终端里 `bsk daemon start`，窗口保持不关
4. 浏览器里已登录淘宝 / 天猫

## 怎么用

```bash
# 1) 准备店铺清单：模板复制成数据目录下的 stores.json，填你自己的店铺
cp references/stores.example.json tmall-run/stores.json

# 2) 跑流水线（BASE 用数据目录）
python scripts/scrape_new.py      tmall-run   # 抓取
python scripts/fix_images.py      tmall-run   # 图片
python scripts/compare_new.py     tmall-run   # 对比
python scripts/gen_dashboard.py   tmall-run   # 看板

# 3) 需要周报时再跑（输出目录 + 周次标签）
python scripts/gen_weekly_report.py tmall-run "<输出目录>" "2026年10月第5周-2026年10月26日"
```

店铺 URL 必须是**商品列表页**（`https://<店>.tmall.com/category.htm` 或
`https://shop<数字>.taobao.com/category.htm`），**店铺首页抓不到商品**。
排序参数不用自己拼，脚本会自动转成 `view_shop.htm?search=y&orderType=newOn_desc`。

## 已知边界

- 天猫列表页**不返回付款人数**，报告里的「销量」记的是**评价数**，与早期的「付款人数」不可比
- 连续访问商品详情页会触发验证码拦截（店铺页不会），抓店铺信息走店铺页
- 淘宝店（`shop<数字>.taobao.com`）首次跑要确认能抓到条数，恒为 0 说明该店不支持店内搜索页

## 目录说明

```
scripts/    scrape_new.py / fix_images.py / compare_new.py / gen_dashboard.py / gen_weekly_report.py
            _tmpl.css（周报样式模板）
references/ stores.example.json（模板，不含真实店铺；真实清单放数据目录）
```

技能目录里**不附带任何真实店铺**，方便整个目录外发。
