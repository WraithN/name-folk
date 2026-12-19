# Namefolk

`namefolk.app` 的第一批站点：名字全部来自校验过的库；AI 生成只从库里挑，已有名字复核则把库内事实、模型意见和待人工确认项分开。

## 直接打开

```
site/index.html          ← 双击即可，纯静态，file:// 下所有功能正常
```

不需要 `npm install`，不需要启服务。名字数据已经内联进 `site/assets/js/db.js`，所以本地打开和线上部署行为一致。

## 目录

```
src/data/          名字种子库（人工整理，带 gloss）：chinese.json / japanese.json / elf.json
src/templates/     页面模板（单文件，token 替换）
scripts/build.py   生成 33 个页面（AI_STUDIO=True 时 35）+ sitemap.xml + robots.txt + db.js + library.json + 404.html + _headers + _redirects + _routes.json；没有独立 /review/thanks/
scripts/check_site.py      上线门禁：死链、绝对内链、资源、head、JSON-LD、sitemap、部署文件、审名块接线、AI 面板与库文件
scripts/test-ai.mjs        /api/name 与 /api/review 的 29 个测试（node --test，不需要真实 key 或网络）
scripts/test-payments.mjs  匿名 code、D1 credits、checkout 与 Waffo webhook 的 14 个测试（需要 node:sqlite 的用例会使用内存 SQLite）
scripts/pinyin.py          拼音音节切分 + 英文重拼（/your-name-in-chinese/ 用）
scripts/expand_library.py  把种子库展开成可入库的 CSV（26,877 行）
scripts/ttslib.py          腾讯云 TTS 的 TC3 签名与合成调用（凭证读 .dev.vars，不入库不打印）
scripts/tts_build.py       构建发音音频：234 条 mp3 + audio-manifest.json，内容哈希命名、幂等可跳过、--verify 离线校验（CI 不需要 key）
scripts/tts-preview.py     十个中文名的试听小样，输出到任意目录，不写 site/（流程见 docs/audio-tts.md）
scripts/lastmod.py         每页 lastmod：读 git 历史写 src/data/lastmod.json，sitemap 与页脚共用这一个日期；内容提交后运行，--check 检查是否过期
functions/api/event.js     POST /api/event：漏斗计数（generate / interest_submit，无 cookie 无 IP）
functions/api/interest.js  POST /api/interest：收邮箱 + 他想要哪个功能（AI 计数写入另见 name.js / review.js）
functions/api/name.js      POST /api/name：AI 取名（模型只返回库内下标 + 理由）
functions/api/review.js    POST /api/review：已有中/日/韩名字的 AI 适配复核（库内事实与模型意见分离）
functions/api/checkout.js  GET 公开 pack 信息；POST 创建 Waffo Pancake session 与 pending 本地订单
functions/api/entitlements.js POST 按匿名 code 查询 name / review 付费余额
functions/api/webhook.js   POST /api/webhook：验签、去重、发放与按订单退款回收 credits
lib/ai-rate-limit.js       按工具独立的每日免费额度、D1 计数、付费预留/失败返还与 90 天旧行清理
lib/access-code.js         NF-… 匿名 bearer code 的规范化与未加盐 SHA-256 哈希
lib/waffo.js               Waffo Pancake checkout、RSA 验签、mode/store 校验与金额比较
functions/api/stats.js     GET /api/stats?token=…：聚合 + leads 明细
db/d1-events.sql           全新库的 events + leads 建表语句（已含当前 event 口径）
db/d1-002-interest.sql     仅旧库升级：把旧 review_click 口径换成 interest_submit，并加 leads 表
db/d1-003-ai-calls.sql     AI 每日计数表；day + tool + 加盐网络哈希，不装则退化为 isolate 内存限额
db/d1-004-ai-packs.sql     付费订单、lot、余额、消费/返还台账、Waffo 退款记录与触发器
site/              构建产物，这就是要上传的东西
site/assets/data/library.json  AI、支付测试与本地兜底共用的裁剪库（build 生成，勿手改）
site/assets/js/ai.js        AI 面板：请求成功用服务端结果，失败退回本地按标签挑
site/assets/js/ai-access.js 匿名 code、余额查询、结账与 ?paid=1 回跳检查；code 不进 URL 或 analytics
site/assets/js/review.js    已有名字复核：分层报告、复制、重试与不含名字的产品事件
docs/ai-name-studio.md     AI 限额、匿名 credits、Waffo 配置、迁移、测试与上线边界
db/schema.sql      名字库表结构 + pick_names() 加权抽样函数（PostgreSQL）
docs/名字库设计.md  字段规范、三层成本结构、到 10–20 万的算式
data/expanded/     展开后的 CSV，列名与 names 表一一对应
```

改数据 → `python scripts/build.py` → 覆盖 `site/`。页面文案在 `scripts/build.py` 的 `PAGES` 里，不散落在 HTML 中。

## 核心页面与目标词

一页一词，不许并列——这是这批页面的排期纪律。

| 路径 | 目标词 | 月搜索量（美国） | KD | 备注 |
|---|---|---|---|---|
| `/` | chinese name generator | 4,400 | 35.4 | 首页只打这一个词 |
| `/chinese-last-names/` | chinese last names | 22,200 | 24.8 | 前 8 全是内页 |
| `/chinese-girl-names/` | chinese girl names | **待补** | 31.7 | 规划师数据不可用，上线前必须补查 |
| `/chinese-boy-names/` | chinese boy names | **待补** | 24.8 | 同上 |
| `/japanese-last-names/` | japanese last names | 90,500 | 38.8 | 硬对手 japanese-names.info，DR 33 |
| `/elf-names/` | elf names | 27,100 | 36 | 第 7 名 DR 4、体验分 11，脆弱 |
| `/elf-name-generator/` | elf name generator | 14,800 | 37.5 | 季节词，12 月冲 60,500 |
| `/japanese-name-generator/` | japanese name generator | 22,200 | 45 | 与 name maker 同组，不许相加 |

每页都有独立的 Title / H1 / meta description、canonical、BreadcrumbList 和 FAQPage 结构化数据，页内互链（首页 ↔ hub ↔ 工具页），`sitemap.xml` 已生成。

## 已知的缺口（没做的部分）

1. **中文性别两页的搜索量还没核**。原调研里这两行是 0 且只到 2026-09，量不可用。页面已经做出来了，但「值不值得投外链」要等补查之后才能定。
2. **名字库现在是 26,877 行，不是 10–20 万**。缺口是「姓 × 名」的算术，扩池子就能到，算式写在 `docs/名字库设计.md` 第 3 节。种子库我按质量优先整理，没有为了凑数生造名字。
3. **Waffo 付费代码已实现，但没有经过真实 sandbox / 商户交易验收，公开构建也还没有购买入口**。现在的一次性 pack 是 AI name / review credits，不是早先设想的「批量 100 个 + CSV + 去广告」。两套 product ID、credits 和价格文案互相独立；不得把本地测试说成已验证的真实收款。
4. **AI 免费额度按工具分开，持久化依赖 D1**。普通静态取名仍不限次数；AI 生成器是每网络/UTC 日 1 次，复核是 3 次，day + tool + 加盐网络哈希分别计数。没有可用 D1 时退化为 isolate 内存计数，跨 isolate / 重启不持久，也没有可信的跨实例付费余额。另有约 400 次/日的全局 aggregate circuit breaker，统计的是免费额度内请求与真实付费预留；被拒绝的重复重试不会继续抬高它。它不是每个用户共享的额度，也不能替代 Cloudflare Rate limiting rule。
5. **没有广告位**。免费层挂广告是原方案，但静态站没接任何联盟代码，避免上线初期空版位。
6. **日文名的读音不做校验**。romaji 是固定列表里的值，不会因为姓和名组合而重新判定读音——真实日语里同一汉字可能有多种读法，这一点页面正文已经写明。

## 视觉与交互约定（按欧美读者习惯定的）

字号只有这 11 级，不允许出现 13.5 这类半像素值：11（小写字母间距 0.1em 的标签）/ 12 / 13 / 14 / 15 / 16 / 18 / 21 / 25 / 27 / 46。间距只有 4 的倍数：4 / 8 / 12 / 16 / 24 / 32 / 48 / 56 / 64，全部走 CSS 变量 `--s4 … --s64`。

| 项 | 约定 | 为什么 |
|---|---|---|
| 字体 | 名字与标题用衬线，界面与正文用无衬线 | 欧美工具站惯例：衬线只承担“内容感”，操作控件一律无衬线，避免整页像杂志 |
| 主色 | 纸色底 + 墨色字 + 单一朱红强调 | 只用一种强调色，按钮与链接同色系，不出现第二种饱和色 |
| 主按钮位置 | 在控件条右侧、结果之上 | 先给控件和 CTA，再给结果；第一版把按钮放在结果下面，是明确的可用性错误 |
| 名字卡层级 | 汉字 27px，拼音 15px 半粗，含义 14px 灰 | 欧美读者读不了汉字，拼音必须是第二主信息，不能当脚注 |
| 名字卡高度 | 卡片高度由网格行 `grid-auto-rows: minmax(148px,auto)` 决定，标签用 `margin-top:auto` 压到底 | 给卡片设 `min-height` 会溢出轨道、把 12px 行距吃掉，看起来像卡片贴在一起 |
| 工具区块结构 | 每个 tool 都是「控件 → 1px 发丝线 → 状态行（大写字距）+ Copy all → 结果 → 全宽发丝线 + 说明」 | 这些工具页结构一致，换页不会有跳动感；elf 页原先筛选项直接压在卡片上 |
| 清单页 | 带列头（Name / Meaning / Frequency），名字与读法同行 | 参照页要能横向扫读，而不是一堆卡片堆叠 |
| 信任行 | Free · No sign-up · Every name explained | 欧美工具站的转化要素，直接写在标题下 |
| 导航 | Chinese / Japanese / Korean / Elf names，当前页带下划线；启用 AI 时增加一个 AI names 菜单，生成器与审名页在页内用真实链接标签切换 | 短标签在这里有歧义，全称更清楚；两个 AI 工具共用入口但保留独立 URL、标题和静态内容 |
| 移动端 | 卡片按 200px 自适应，窄屏自动两列 | 单列会让一张卡占满整行，留白过多 |
| 社交分享 | 1200×630 OG 图，`src/templates/og_card.html` 渲染而来 | 之前没有 OG 图，分享出去是空白卡 |
| 本地预览 | `file://` 下脚本把 `dir/` 改写成 `dir/index.html`，线上不生效 | Chrome 打开本地目录会显示目录列表而不是 index.html |

## 当前公开构建仍以需求收集为主

`AI_STUDIO = False` 时，公开页面没有 AI 工具、价格、购物车或购买按钮；`/pricing/` 仍是"排队表"，让访客挑一个需求方向留下邮箱。这不等于仓库没有支付代码：checkout、entitlements 和 Waffo webhook 已随 Functions 提供，只是隐藏构建没有入口。**如果不希望隐藏期间仍能直接调用 API 创建结账，就不要在 Pages 配完整 Waffo 结账条件。**

| 需求方向 | 说明 |
|---|---|
| Bulk export | 一次导出 100 个名字（CSV/PDF），读音和含义都填好 |
| Commercial batch | 商用批量：游戏、品牌、小说用 |
| Name review | 谐音、字辈/家族冲突、场景适配；AI 复核已构建但默认隐藏，不等于人工服务已开放 |
| From your own name | 用你自己现有的名字生成一个中文/日文名 |

入口只有两个，都由 `build.py` 生成：

- **结果区下方**（只在首页 / 日文 / 精灵三个生成器页）：标题带当前那个名字（`data-interest-name` 由 `app.js` 的 `nf:results` 事件填进去），下面就是那个邮箱框。姓氏/精灵名录这类列表页**不放**——那里没有"这一个名字"可问。
- **`/pricing/`**：一条带 `select` 的表单，能记录访客要的是哪一个功能。

三条不能为了转化删掉的文案约束：

1. 谐音只标**明显的**，方言（粤语 / 闽南 / 客家）判不了就说判不了
2. 不承诺"保证没有谐音梗"——任何这样承诺的版本都是骗人的
3. 隐藏构建的页面仍明确写"No payment is connected, no price is set"；只有真正开放并完成验收后才能改成在售文案

**支付回跳没有单独的 `/review/thanks/`**。Waffo 成功回跳到对应工具页的 `?paid=1`（name → `/ai-name-generator/`，review → `/name-review/`），`ai-access.js` 再查询匿名 code 的余额。不要新增或宣称一个不存在的独立回执页。

## 埋点：/api/event + /api/interest（无 cookie、无 IP）

只回答一个问题：看到名字的人里，有多少人愿意留下邮箱。

| 接口 | 存什么 |
|---|---|
| `POST /api/event` | `kind`（`generate` / `interest_submit` / `paid`，白名单外一律 400）、`path`、`name`（**来自我们自己的名字库，不是用户输入**）、`culture` |
| `POST /api/interest` | `email`、`feature`、`day`、`path`、`name`；同一 (email, feature) 只留一行，所以计数是"多少人要"，不是"点了多少次" |
| `GET /api/stats?token=…` | 上面的聚合 + leads 明细（前 500 条） |

**不存**：IP、User-Agent、Referer、cookie、session id。没有 D1 绑定时两个写接口都直接回 204 并丢弃——计数坏了不能连累页面。表单带蜜罐字段，机器人提交静默丢弃。

**有人留邮箱时会发一封通知**（Resend）。`functions/api/interest.js` 在 lead 真正插入后（重复提交不发）用 `waitUntil` 异步发信，所以访客的提交永远不会因为发信失败而报错。三个环境变量都在 Pages 项目里，代码里只有 `env.*`：

| 变量 | 说明 |
|---|---|
| `RESEND_API_KEY` | secret_text，控制台保存后不可再读 |
| `NOTIFY_TO` | 收件邮箱（默认 `nathon.wang713@gmail.com`） |
| `NOTIFY_FROM` | 默认 `Namefolk <onboarding@resend.dev>`；没有验证域名前，Resend 只允许发到账号本人的邮箱 |

验证过：提交一次 → 收到主题 `[Namefolk] someone asked for <feature>`，Resend 侧 `last_event=delivered`；用同一邮箱+同一功能重复提交 → 不重复发信。

**以后想以 `support@namefolk.app` 发信**（给买家回审名结果）：Resend → Domains → Add domain → 把三条 DNS 记录加到 Cloudflare → 通过后把 `NOTIFY_FROM` 换成 `Namefolk <support@namefolk.app>`。

读数据（需在 Pages 项目的 production + preview 环境变量里配置 `STATS_TOKEN`；不要把真实 token 写进仓库）：

```
curl "https://name-folk.pages.dev/api/stats?token=<STATS_TOKEN>"
```

返回三段：`rows`（按天按事件的计数）、`features`（每个功能有多少人要）、`leads`（邮箱明细，用来发"功能上线了"的那封信）。

或者在 D1 控制台跑 SQL：

```sql
SELECT feature, COUNT(*) n FROM leads GROUP BY feature ORDER BY n DESC;   -- 下一步该做什么，看这张
SELECT day, kind, COUNT(*) n FROM events GROUP BY day, kind ORDER BY day DESC;
```

第一条是最有用的：它直接给出功能排序，而不是页面流量。

全新环境：

```
wrangler d1 create namefolk-events
wrangler d1 execute namefolk-events --remote --file db/d1-events.sql
# 然后在 Pages 项目 Settings → Bindings 里加 D1：变量名 DB；环境变量加 STATS_TOKEN
```

全新库的 `d1-events.sql` 已包含 `leads` 和当前 `events` CHECK 口径；`d1-002-interest.sql` 只用于从旧版 `events` 升级，不要把它当成全新库的必跑迁移。AI / 付费所需的 `d1-003`、`d1-004` 见下一节。若 preview 与 production 绑定不同 D1，要分别初始化和迁移。

90 天前的数据可以直接删（漏斗只关心一个季度）：`DELETE FROM events WHERE day < date('now','-90 day');`

## AI 取名与已有名字复核：/ai-name-generator/、/name-review/

> **当前文档口径：AI 页面未公开发布；隐藏构建使用 `AI_STUDIO = False`（2026-12-17 起隐藏）。** `scripts/build.py` 与 `scripts/check_site.py` 的同名开关必须一致。False 时不构建 `/ai-name-generator/` 和 `/name-review/`，也不加导航、页脚、sitemap、首页索引及相关内链，`/about/`、`/privacy/`、`/terms/`、`/pricing/` 与 `/chinese-name-check/` 里指向 AI 功能的段落会回到未上线文案。本地验收可能临时改成 `True` 并重新构建；应以两处开关、最后一次 build 产物和实际部署 URL 分别判断，不能把本地开启当成已上线。隐藏构建没有公开 AI 价格或 checkout UI，但 `name` / `review` / `checkout` / `entitlements` / `webhook` API 代码仍随 Functions 提供。没有 `OPENAI_API_KEY` 时 AI 请求回 503；若配完整 Waffo 环境，直接请求 API 仍可能创建真实结账，所以隐藏期间不要配置你不想公开暴露的收款能力。这里不代表任何生产环境变量或真实支付已经验收。

一句话：**模型只挑，不写。** 它收到的是「编号 + 名字 + 读音 + 释义」的候选清单，返回的是 `{"given": 12, "surname": 3, "why": "..."}`。服务端拿到下标后，**用 library.json 重新组装**名字、读音、释义——模型输出的任何名字文本都不会被采信。所以不可能出现编造的汉字、错的拼音、假的词源。

- 前端：`site/assets/js/ai.js`。成功 → 渲染服务端结果；`503 / 429 / 404 / 502` → 用同一个 library.json 在浏览器里按标签挑 3 个，并在面板顶部**明说**「这些是按标签的库内挑选，模型没读你的需求」。
- 页面本身是静态的：表单、示例结果、五节说明和 FAQ 都在 HTML 里，关掉 JS 也有内容可读。
- 硬约束：`/api/name` 检查同源请求；body ≤ 4KB；culture / gender / tag 白名单或过滤；蜜罐字段；每网络/UTC 日 1 次免费额度，之后只能使用 name 付费 credits；上游超时 25s；上游错误信息不外泄。

### 已有名字复核：/name-review/ + POST /api/review

面向已经有中/日/韩名字、想判断是否适合本人使用、虚构角色或品牌的欧美访客。它和生成器共用模型配置与 `ai_calls` 表，但免费额度按 tool 分开：review 是每网络/UTC 日 3 次，不占用 name 的 1 次；付费 credits 也只能用于 review。它**不共用“模型只能选库内名字”的约束**，因为用户输入的名字可能在库外。

- 服务端只把**精确命中的库内姓氏/名字**作为已核验事实返回；库外 writing、用户自报的读音/释义都会明确标成未核验。
- 模型只输出适配判断、优点、注意点和该问母语者的具体问题；不得编造读音、释义、频率、年代、方言谐音结论、商标可注册性或命理判断。
- 家族“必须包含 / 必须避免”的字符由服务端做确定性的子串检查；完整名字有多种姓氏切分时返回候选，不强行拼一个确定答案。
- 前端所有模型文本走 `textContent`，报告分为 checked facts / AI opinion / native-speaker questions；支持复制、重置、失败保留表单和 390px 移动布局。
- pvuv 事件只有 `review_submit` / `review_complete` / `review_error`，属性仅含 culture、use、verdict、matched、error code；**名字、读音、释义、备注、邮箱绝不进入事件**。
- 复核请求体 ≤ 4KB，上游超时 30s、`max_tokens: 900`；无 key 返回 503，页面明确说不可用，不伪造本地 AI 报告。

AI 环境变量（Pages 项目 → Settings → Variables；name / review 共用模型配置）：

| 变量 | 必填 | 说明 |
|---|---|---|
| `OPENAI_API_KEY` | 真实模型调用必填 | 缺失时 AI 接口回 `503 ai_unconfigured`，生成器退回库内挑选；secret_text，保存后不可再读 |
| `OPENAI_BASE_URL` | 否 | 默认 `https://api.openai.com/v1`，任何 OpenAI 兼容端点都可以 |
| `OPENAI_MODEL` | 否 | 默认 `gpt-4o-mini` |
| `AI_SALT` | 强烈建议 | 免费额度网络哈希的 pepper；应使用私密随机值。未设置时代码有固定兜底值，不能视为强匿名化 |
| `DB`（D1 binding） | 免费持久计数与全部付费功能必需 | 绑定名必须是 `DB`；付费 code 余额、订单、lot 和台账都在 D1 |

### 免费额度、付费 credits 与匿名 code

- `/api/name`：**1 次免费模型请求/网络/UTC 日**；`/api/review`：**3 次**。哈希输入包含 day、tool 和加盐网络标识，所以两个工具的免费额度互不占用，而不是旧的共享 12 次。
- 通过同源/body/字段校验、且 key 与 library 检查通过后才进入配额阶段；这些校验失败通常不计数。进入配额后的上游失败、超时或无效模型输出**仍消耗免费次数**，免费次数不会自动返还。
- 付费 credits 分 `name` / `review`，只能用于对应工具，并在该工具的免费额度用完后才使用。付费请求先在 D1 原子预留 1 credit，再调用 provider；上游错误、超时或无效输出通过幂等返还台账退回原 lot。返还写入本身若遇到 D1 故障，需要按 consumption / refund ledger 对账。
- 匿名 code 形如 `NF-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX`：`NF-` 后是 **8 组、共 32 个十六进制字符**，规范形式总长 **42**。它是 128-bit bearer credential；浏览器保存在 localStorage，服务端只存**未加盐 SHA-256** 哈希（轮换 `AI_SALT` 不能使付费 code 失效）。
- code 通过 `X-AI-Code` 请求头或 POST body 发送，**不得放进 URL、analytics 或应用日志**，也不会发送给 Waffo。`POST /api/entitlements` 查两个工具的余额，`GET/POST /api/checkout` 分别读公开 pack / 创建结账。知道 code 就能使用对应 credits，丢失且浏览器数据被清除后无法由站点找回。
- 没有可用 D1 时，免费限额退化为 **isolate 内存 Map**：跨 isolate、重启和部署之间不持久，也没有可信的付费余额或扣款。约 400 次/UTC 日的全局 aggregate circuit breaker 只是额外的总量保护，不是每用户共享预算，也不是无 D1 时的持久限流。真正抗滥用仍应配置 Cloudflare Rate limiting rule。

### D1 迁移

全新统计库先按上一节执行 `db/d1-events.sql`；`d1-002-interest.sql` 只用于旧库升级。AI 与付费功能按需执行：

```
wrangler d1 execute namefolk-events --remote --file db/d1-003-ai-calls.sql
wrangler d1 execute namefolk-events --remote --file db/d1-004-ai-packs.sql
```

- `d1-003-ai-calls.sql`：`ai_calls` 每日计数。主键仍是 `(day, ip_hash)`，但 `ip_hash` 已包含 tool，所以无需给旧表加列即可分开计数。
- `d1-004-ai-packs.sql`：`ai_orders`、`ai_credit_lots`、`ai_entitlements`、消费/返还台账、`ai_order_refunds` 及相关触发器。付费流程依赖这些表。
- preview 与 production 若使用不同 D1，必须**分别**执行；若共用同一个库，则不要重复假设两套环境隔离。
- D1 计数成功后，每个 isolate 每天首次计数会顺带清理 90 天前的 `ai_calls`；这不是独立 cron。没有 AI 流量时旧行不会按时消失，需要空闲也清理就把迁移文件中的 DELETE 接入外部计划任务。

### Waffo Pancake：可选的一次性付费 pack

`name` 与 `review` 使用**各自独立**的 Waffo product ID、credits 数量和显示标签。checkout 只有在以下条件全部满足时才开放：`DB` 可用、该工具的 pack 配置完整、Waffo 结账认证完整、`WAFFO_STORE_ID` 与可验证当前 mode webhook 的公钥存在。缺任一条件，公开 pack 返回不可售，POST checkout 拒绝创建会话。

| 变量 | 必填 / 默认 | 说明 |
|---|---|---|
| `WAFFO_NAME_PRODUCT_ID` / `WAFFO_NAME_CREDITS` | 售卖 name pack 时必填 | name 专用产品与一次性 credits 数（正整数） |
| `WAFFO_NAME_PRICE_LABEL` | 建议 | 仅显示，例如 `$9`；不是服务端定价 |
| `WAFFO_REVIEW_PRODUCT_ID` / `WAFFO_REVIEW_CREDITS` | 售卖 review pack 时必填 | review 专用产品与一次性 credits 数，勿与 name 混用 |
| `WAFFO_REVIEW_PRICE_LABEL` | 建议 | 仅显示，需与对应 Waffo 产品实际收费一致 |
| `WAFFO_STORE_ID` | 售卖必填 | 必须与签名事件中的 storeId 完全一致，防止其他 store 的有效事件重放 |
| `WAFFO_STORE_SLUG` | 二选一 | store-slug 认证；与 merchant 私钥方式任选其一 |
| `WAFFO_MERCHANT_ID` + `WAFFO_PRIVATE_KEY` | 二选一，必须成对 | merchant 签名认证；不能只配一半。RSA 私钥的 PKCS#1 / PKCS#8 PEM 均可，支持把换行写成 `\n` |
| `WAFFO_ENVIRONMENT` | `test` / `prod`；未设默认 test | 非法值会关闭 checkout；webhook 也按当前 mode 拒绝不匹配事件 |
| `WAFFO_WEBHOOK_PUBLIC_KEY_TEST` | test mode 售卖必填（或用通用 fallback） | 验证 test webhook；支持 Waffo 的 SPKI/PKCS#8 公钥及 PKCS#1 `RSA PUBLIC KEY` 包装 |
| `WAFFO_WEBHOOK_PUBLIC_KEY_PROD` | prod mode 售卖必填（或用通用 fallback） | 验证 prod webhook |
| `WAFFO_WEBHOOK_PUBLIC_KEY` | 可选通用 fallback | 当前 mode 没有专用 key 时才使用；生产建议使用 `_PROD` |
| `WAFFO_CURRENCY` | 否，默认 `USD` | 传给 checkout 的三位币种代码；必须与 Waffo 产品配置一致 |
| `PUBLIC_SITE_ORIGIN` | 否 | 构造成功回跳的站点 origin；未设时使用请求 origin |
| `WAFFO_API_BASE` | 仅测试 / 代理 | 覆盖 Waffo API base；不要把它当作生产必备配置 |

**价格标签不是报价。** `*_PRICE_LABEL` 只负责展示，实际扣款以对应 Waffo product、checkout 币种和结算页为准；上线前必须逐项核对产品 ID、credits、标签、币种以及税费/买家费用，不能假设标签已含税或与最终金额完全相同。

Webhook 为 `POST /api/webhook`，必须接收**原始请求体**并验证 `X-Waffo-Signature: t=<ms>,v1=<base64>`：签名内容是 `${t}.${rawBody}`，允许 45 分钟时间窗，并检查 mode 与 store。`order.completed` 通过购买台账主键保证只发放一次；重复投递安全。`refund.succeeded` 只有在退款金额与原始扣款金额**完全相等**时才自动回收该订单 lot 的剩余 credits，不影响同一 code 的其他订单。部分退款、金额未知、以及无法确认是否已累计全额的多笔部分退款都会记录为 `needs_review`，**不会猜测并自动撤销**。

目前**没有管理员退款审核/操作 UI**：运营人员需要对照 Waffo 与 D1 中的订单、退款记录处理，不能把 webhook 记录页或自动退款后台说成已经存在。代码与本地测试也**尚未完成真实 Waffo sandbox checkout 或真实商户/webhook 验证**；上线前必须补做，不得声称已经跑通生产收款。

### 测试

```
python scripts/build.py                 # 生成测试读取的 site/assets/data/library.json
node --test scripts/test-ai.mjs         # 当前 29 个：校验、库内重建、复核边界、错误处理、name/review 独立免费额度
node --test scripts/test-payments.mjs   # 当前 14 个：code、金额、checkout、entitlements、webhook、退款、原子消费/返还、PEM
```

两套测试都不需要真实网络、OpenAI key 或 Waffo 凭证。支付测试使用 `node:sqlite` 对内存数据库执行真实迁移和触发器；建议使用当前 Node 22.x / 24，较早的 Node 22 可能需要：

```
node --experimental-sqlite --test scripts/test-payments.mjs
```

### 内容日期

改了任何页面内容之后，再同步一次每页日期（否则 sitemap 会声称这些页面没变）：

```
python scripts/lastmod.py    # 重写 src/data/lastmod.json
python scripts/build.py      # sitemap 与页脚改用新日期
```

没有真 key 时，`wrangler pages dev site` 能跑通生成器的 503 → 本地兜底；复核页则显示 AI 未配置。真实调用要等 Pages 上配了 `OPENAI_API_KEY`，并分别对 `/api/name` 和 `/api/review` 做一次真实 provider 验收；在那之前，**不要**在页面或 README 里声称模型已经跑通。

### 上线清单（尚未据此声称生产已验收）

1. `scripts/build.py` 与 `scripts/check_site.py` 顶部的 `AI_STUDIO` 同步改为 `True`（不一致时门禁报错）。
2. 绑定 D1，并执行 `db/d1-003-ai-calls.sql`；若开放付费 packs，再执行 `db/d1-004-ai-packs.sql`。preview / production 分库时分别执行。
3. 配置 `OPENAI_API_KEY` 与私密 `AI_SALT`，按需配置 `OPENAI_MODEL` / `OPENAI_BASE_URL`。环境变量只对新部署生效。
4. 若开放售卖，配齐对应 NAME / REVIEW 产品、认证、store、mode、webhook key 和币种；在 Waffo 后台配置指向 `/api/webhook` 的事件通知，先验证 test，再按真实商户合同核对 prod。
5. 确认 90 天 `ai_calls` 清理与隐私文案一致，并决定是否用外部计划任务执行迁移文件中的 DELETE。
6. 运行 `python scripts/build.py && python scripts/check_site.py && python scripts/linkgraph.py`，再运行上述两套 Node 测试。
7. 部署后分别从 `/ai-name-generator/` 与 `/name-review/` 发真实 provider 请求，确认 200、报告分层正确、analytics 无名字、移动布局可用；如开放支付，还需真实 sandbox 结账、webhook 发放、余额与退款路径验收。
8. 记住成功回跳是对应工具页的 `?paid=1`，没有单独 `/review/thanks/`。

**本地预览**（不上线）：在临时 worktree 把两处 `AI_STUDIO` 改成 `True` → `python scripts/build.py` → 用本地静态服务打开 `site/ai-name-generator/` 或 `site/name-review/`。静态服务没有 `/api/*`：生成器会走库内兜底，复核页会显示请求失败；要看真实 503/调用链路用 `npx wrangler pages dev site`。不要为了预览在主工作区留下开启状态或提交 `site/name-review/`。

## 部署

```
python scripts/build.py        # 重新生成 site/
python scripts/check_site.py   # 门禁：不过就别上传
npx wrangler pages deploy site --project-name name-folk --branch main
```

`site/` 整个目录就是交付物，任意静态托管都能跑（Cloudflare Pages / Netlify / S3）。`site/` 里已经带上 Cloudflare Pages 需要的三个文件：

| 文件 | 作用 |
|---|---|
| `_headers` | 安全头（nosniff / Referrer-Policy / X-Frame-Options / HSTS / CSP）+ 缓存策略。CSP 是按「全站同源、无外链、无字体 CDN」写的；接了新的外部资源要同步放宽 |
| `_redirects` | **故意没有规则**：Pages 的 `_redirects` 只接受相对路径的 source，写 `https://www.…` 会被直接丢弃（wrangler 会警告 `Only relative URLs are allowed`）。www → apex 必须用控制台的 Redirect Rule，文件里只留了说明 |
| `404.html` | 自定义 404，`noindex`。Pages 会把任意未命中的路径都交给它，所以它内部一律用根绝对路径 `/assets/...` |

### 内链是相对路径，canonical 是绝对路径

`<a href>` 一律页面相对（`../chinese-girl-names/`），因为同一份构建要能在三种环境下都对：

- 正式域 `https://namefolk.app/xx/`
- `*.pages.dev` 预览（绝对内链会跳到还没源站的正式域，直接超时）
- 本地 `file://` 双击

`BASE`（`https://namefolk.app`）只出现在 canonical、`og:url`、`og:image`、JSON-LD 和 sitemap 里——这些按规范必须是绝对地址。**换域名改 `scripts/build.py` 顶部的 `BASE` 再重建**，`check_site.py` 会按同一个 `BASE` 校验 canonical 与 sitemap 是否一致。

### 上线顺序

1. 建 Pages 项目 → 上传 → 绑自定义域 `namefolk.app`（DNS 已在 Cloudflare，绑完即生效）
2. 确认 `https://namefolk.app/` 200，`/chinese-last-names` 308 到带斜杠的地址
3. 在 GSC 提交 `https://namefolk.app/sitemap.xml`
4. **不要在绑域名之前把 `*.pages.dev` 交给搜索引擎**：canonical 指向正式域，先收录预览版等于自己造重复内容

统计脚本由 `scripts/build.py` 顶部两个常量控制：`CF_ANALYTICS_TOKEN` 留空则不输出 Cloudflare beacon，`PVUV_SITE_ID` 留空则不输出 pvuv 脚本；两个都留空时零第三方脚本。仓库内当前只启用 pvuv，且 `analytics_block()` 硬编码 `data-cookieless="always"`（不写 cookie、不写 localStorage，访客 ID 只是当次页面加载的内存随机值，无法跨访问关联）和 `data-sensors="off"`（不采集移动端传感器）。`_headers` 的 CSP 已放行 `www.pvuv.ai`（脚本）与 `in.pvuv.ai`（上报）。此外 Cloudflare 控制台的 Pages Web Analytics 会在边缘响应里自动注入它自己的无 cookie beacon：它不在本仓库代码中（`CF_ANALYTICS_TOKEN` 仍为空），由控制台开关控制。两类脚本的采集项、处理方与保留方式都在隐私页逐条写明。
