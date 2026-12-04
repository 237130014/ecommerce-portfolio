# 运行说明

## 浏览器与采集

使用专用会话中已经打开的授权罗盘页。端口沿用登录技能或上次已验证的榜单会话。若罗盘提示登录或角色权限，在原有授权窗口中走官方入口。

采集器沿用销售榜单技能的本机 CDP 连接和检查点写入方式，通过网页控件操作筛选和分页。Python 需要 `websocket-client`。在技能目录运行下列命令，使用本次会话的实际端口和可写运行目录。

```powershell
python -X utf8 scripts/capture_keywords.py --port $port --open
python -X utf8 scripts/capture_keywords.py --port $port --inspect
python -X utf8 scripts/capture_keywords.py --port $port --run-dir $runDir
```

- `--open` 复用搜索词榜单页，或在唯一已授权罗盘标签页打开该页面。
- `--inspect` 读取当前搜索词榜单的筛选条件。
- `--run-dir` 负责切换「最近7天」、逐类翻页与保存 `capture.json`。抓取中断时沿用同一目录，已通过核验的类目从检查点复用。每次新的统计区间使用新目录。
- 遇到环比选择不符、词类型未全选、全页涨幅未返回或类目筛选不一致时，先用原会话核对页面，再继续。每类以页面总条数为准。

## Excel 导出

工作表依次为银项链、银耳饰、银手镯、银手链和银戒指。表头依次为排名、搜索词分类、关键词、搜索uv指数、搜索uv指数涨幅、搜索点击率指数、机会指数、成交金额指数、销售量指数。A:I 为数据列，按模板保留筛选。关键词按文本写入，指数按数值写入，涨幅按数值百分比保留两位，页面缺失标记原样写入。以实际统计日期命名文件，例如 `2026-11-27至12-03 唯品会关键词.xlsx`。

读取 Spreadsheets 技能并通过工作区依赖工具找到捆绑的 Node.js 和模块路径。示例在技能目录执行，`$nodeExe` 与 `$nodeModules` 为该工具给出的路径，`$outputFile` 为最终的绝对路径。Python 出表后的筛选恢复和验收分别需要 `lxml` 与 `openpyxl`。

```powershell
$skillDir = (Get-Location).Path
$template = Join-Path $skillDir 'assets/keyword-ranking-template.xlsx'
$staged = Join-Path $runDir 'draft.xlsx'
$capture = Join-Path $runDir 'capture.json'
Copy-Item -LiteralPath (Join-Path $skillDir 'scripts/export_keywords.mjs') -Destination $runDir
if (!(Test-Path -LiteralPath (Join-Path $runDir 'node_modules'))) {
    New-Item -ItemType Junction -Path (Join-Path $runDir 'node_modules') -Target $nodeModules | Out-Null
}
& $nodeExe (Join-Path $runDir 'export_keywords.mjs') $template $capture $staged
python -X utf8 scripts/preserve_filters.py $staged $outputFile $template $capture
python -X utf8 scripts/verify_keywords.py $outputFile $capture $template
```

用户提供同结构的新版参考表时，用其路径替换 `$template`。查看运行目录中的五张预览，确认表头、关键词、数值和百分比显示正常。最终交付工作簿即可。
