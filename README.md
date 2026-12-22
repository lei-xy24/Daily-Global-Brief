# 🌐 每日全球简报

每天自动整理全球大事（AI、科技巨头、市场、加密、地缘、中国科技、科学、融资并购），生成网页版并推送到微信。

## 工作流程

```
fetch.py（31 个 RSS 源 + 实时行情）
  → data/raw/D.digest.md（约 700 条原始新闻）
  → AI 编辑（Antigravity 定时任务，按 EDITORIAL.md 筛选、聚类、点评）
  → data/briefs/D.brief.json
  → render.py → briefs/D.html / D.md + Server酱微信 & 邮件推送 + 自动 git push 到 GitHub 归档
```

## 文件说明

| 文件 | 作用 | 你会改它吗 |
|---|---|---|
| `EDITORIAL.md` | **AI 编辑手册**：收什么、不收什么、每板块几条、写作风格 | ✅ 经常改，调简报口味就改这里 |
| `config/sources.json` | 新闻源列表 + 行情关注列表 | ✅ 想加减信源或股票时改 |
| `config/secrets.json` | Server酱 `serverchan_sendkey` & 邮箱 `email` 配置（不要分享） | 填一次 |
| `fetch.py` | 抓取新闻和行情（只用标准库） | 一般不用 |
| `render.py` | 校验、渲染网页、更新 7 天记忆、微信/邮箱推送 & GitHub 归档 | 一般不用 |
| `briefs/` | 产出：`latest.html` 是最新一期，`index.html` 是往期 | 看 |
| `data/history.json` | 已报道事件的记录，用于跨天去重 | 不用 |

## 常用命令

```bash
cd ~/Desktop/"AI 晨报"
python3 fetch.py                    # 手动抓取
python3 render.py 2026-12-23            # 重新渲染某天（仅本地）
python3 render.py 2026-12-23 --git-push # 渲染并推送到 GitHub 归档
python3 render.py 2026-12-23 --push     # 渲染 + 微信推送 + GitHub 归档
open briefs/latest.html                 # 打开最新一期
```
