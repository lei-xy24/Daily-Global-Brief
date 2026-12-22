# AI 晨报（每日全球简报）· 项目说明

> 这个文件会在本项目的每个会话里自动加载。完整背景见 [HANDOFF.md](HANDOFF.md)，需要了解设计决策和历史时再读。

## 这是什么
用户（计算机博士生）的个人每日简报，替代刷新闻。每天北京时间 07:15，Antigravity 定时任务「每日全球简报 (Daily Global Brief)」自动运行：抓取 31 个新闻源和行情，AI 编辑筛选点评，生成网页并通过 Server酱（微信）与 SMTP 邮件推送，同时自动归档到 GitHub。

## 目录结构
- `EDITORIAL.md`：**AI 编辑手册**（流程、选稿方针、JSON 格式）。调整简报口味只改这里。
- `config/sources.json`：RSS 源和行情关注列表；`config/secrets.json`：Server酱 SendKey / 邮箱 SMTP 授权码 / PushPlus token（**绝不能输出、提交或外传**）
- `fetch.py`：抓取 → `data/raw/D.json` + `data/raw/D.digest.md`
- `render.py`：校验 `data/briefs/D.brief.json` → `briefs/D.html|md|json`、`latest.html`、`index.html`，更新 `data/history.json`（7 天去重记忆），`--push` 推送微信/邮箱并自动将 `briefs/` 提交推送到 GitHub（`--git-push` 可单独推 GitHub）
- 定时任务配置：`~/.gemini/config/sidecars/daily-global-brief/sidecar.json`（改了项目路径或命令就同步改这里）

## 约定
- 只用 Python 标准库（机器上是 Python 3.15，没有 pip 包），不要引入第三方依赖。
- 路径里有空格：命令里必须写 `"/Users/mac/Desktop/AI 晨报/..."`。
- 回复用户用中文。行情数字只能来自接口，新闻事实只能来自信源，不能编造。
- 如果你是定时任务启动的编辑会话：只需按 `EDITORIAL.md` 执行，忽略本文件中的开发事项。
- 改动 `EDITORIAL.md` 或脚本后，先手动跑一遍 `fetch.py` 和 `render.py`，确认没问题再结束。
