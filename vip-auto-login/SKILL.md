---
name: vip-auto-login
description: "启动或复用已授权的 Chrome 或 Edge 专用会话，打开唯品会供应商后台并核验登录状态。用于唯品会登录、浏览器会话接续，以及为魔方罗盘榜单抓取准备登录状态。"
---

# 唯品会登录与会话接续

1. 从技能目录运行 `python -X utf8 scripts/open_session.py --browser chrome`。使用 Edge 时，将浏览器选项改成 `edge`。脚本用本机专用浏览器配置打开官方供应商入口，并输出 JSON 状态和调试端口。
2. `SUPPLIER_HOME` 表示已经到达供应商首页。核对供应商和品牌，再进入后续业务页面。出现 `SIGN_IN_REQUIRED` 时，在同一个窗口完成官方登录和验证，然后用 `python -X utf8 scripts/open_session.py --inspect-port <端口>` 核对结果。若短暂显示 `LOADING`，页面加载后用同一命令复核。
3. 继续抓取榜单时，使用 [唯品会销售榜单技能](../vip-sales-ranking/SKILL.md)。从这个窗口打开罗盘，再把上一步输出的端口传给榜单技能。正式采集前由榜单技能核对页面、日期和筛选条件。

专用浏览器配置保存在本机。登录成功的浏览器窗口会保留，后续运行可复用它的授权会话。验证码由操作者在官方页面完成。罗盘返回权限提示时核对供应商身份和账号角色。

浏览器启动方式采用 Chrome 官方说明中的[独立用户数据目录与本机调试端口](https://developer.chrome.com/docs/devtools/remote-debugging/local-server)。
