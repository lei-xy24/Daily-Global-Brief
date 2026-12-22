# 项目交接文档

> 来源会话：[最初的规划和搭建会话](conversation://cd6f6e75-0d27-40bf-956a-96045fa868e9)（2026-12-23）。以下是从那次会话整理出来的全部关键信息。

## 1. 需求（用户原话整理）
- 每天整理"全球发生了什么大事"，**替代看新闻**。关注前沿、科技、有影响力的大事，比如特朗普的政策、马斯克、英伟达、股市。
- **不要**无聊、没人在意的新闻，也不要例行公事的政治新闻。
- 先自己用；跑顺了再考虑公开，做成公众号、Newsletter 或电报频道，作为 AI 副业的第一步。

## 2. 已确定的设计决策
| 项 | 决定 |
|---|---|
| 板块 | AI 前沿、科技巨头、宏观与市场、加密货币、全球政治、中国科技与商业、科学突破、融资并购（8 个全要） |
| 形式 | 今日三句话 → 头条 3-5 条 → 市场面板 → 各板块（每个 0-6 条）→ 未来日程；每条 = 标题 + 2-3 句事实 + 「为什么重要」 + 来源链接 |
| 语言 | 中文撰写，专有名词保留英文，优先引用英文一手信源 |
| 时间 | 每天 07:15 开始运行（cron `CRON_TZ=Asia/Shanghai 15 7 * * *`），约 07:30 送达。选这个时间是因为能带上隔夜美股收盘 |
| 运行方式 | Antigravity 定时任务，用用户自己的额度，不另配 API Key |
| 交付 | 本地网页（`briefs/latest.html`、往期 `index.html`）+ GitHub 自动归档（`lei-xy24/Daily-Global-Brief`）+ Server酱微信推送（兼容 PushPlus） |
| 关注列表 | 标普/纳指/道指/上证/恒指/日经/VIX；NVDA TSLA AAPL MSFT GOOGL META AMZN TSM；美10年期国债收益率、美元指数、美元/人民币、黄金、原油；BTC ETH SOL |
| 涨跌颜色 | 中国习惯：红涨绿跌 |

## 3. 架构要点（为什么这么设计）
- **脚本抓、AI 编**：抓取是确定性的、不耗额度；AI 只负责判断和写作。
- **行情由 render.py 直接渲染**，AI 不写价格，杜绝编造数字。
- **AI 用 `refs: [id]` 引用新闻**，由 render.py 换成真实链接，杜绝编造链接，也省 token。
- **校验闭环**：render.py 校验 JSON，报错后 AI 修正重跑。
- **跨天记忆**：`data/history.json` 保存最近 30 天的标题，digest 里列出最近 7 天，避免重复报道；有新进展时标记 `followup`。

## 4. 踩过的坑
- Yahoo 行情接口会拒绝完整的 Chrome UA（返回 429），所以 `fetch.py` 里 Yahoo 请求单独用 `"Mozilla/5.0"`。
- TechCrunch 正好相反，必须用完整浏览器 UA（否则 403），所以默认 UA 是 Chrome。
- CoinDesk RSS 返回 429 → 换成 Cointelegraph。36 氪 RSS 返回反爬 JS 页、华尔街见闻接口返回空 → 已移除，不要尝试绕过反爬。
- PushPlus 免费版：content ≤ 2 万字、title ≤ 100 字，必须实名认证；微信通知里可能只显示标题。Google News 链接很长（约 250 字符），所以推送版每条只放一个链接，并优先选短的直链。render.py 会按"完整版 → 精简版 → 无链接版"逐级降级。
- search_web 返回的是 `vertexaisearch...` 跳转链接，尽量不要放进简报。
- digest 约 110KB，read_file 单次上限约 46KB，要分段读。
- 写"即将发生"的事件之前先搜一下结果，避免把已经发生的事写成"待揭晓"（第一期的星舰回收就是凌晨还没出结果）。

## 5. 当前状态（2026-12-23）
- ✅ 第一期已生成（41 条），见 `briefs/2026-12-23.html`，并已配置自动 `git push` 归档至 GitHub（`git@github.com:lei-xy24/Daily-Global-Brief.git`）
- ✅ 定时任务已创建（采用晚上正常合盖、早上开盖唤醒自动补跑的方式），**默认是关闭的**，需要用户在 Automations 页面点 Enable
- ⏳ Server酱 SendKey 未配置（`config/secrets.json` 中 `serverchan_sendkey` 为空）→ 配置后跑一次 `python3 "/Users/mac/Desktop/AI 晨报/render.py" 2026-12-23 --push` 测试推送
- ⏳ 项目路径含空格，定时任务的权限授权（command 授权）还没在真实定时运行中验证过 → 建议开启后在 Automations 页面点一次 Run Now，确认没有命令被自动拒绝

## 6. 后续想法（未做）
- 根据用户阅读反馈调整 EDITORIAL.md（篇幅、板块权重、点评锐度）
- 周末合并成周报；晚间增加 A 股收盘补充版
- 公开发布：公众号排版导出、Newsletter（如 Buttondown/Substack）、Telegram 频道
- 语音播客版（TTS），通勤时听
- 补充中文财经快讯源（需要找到允许程序访问的正规接口）
