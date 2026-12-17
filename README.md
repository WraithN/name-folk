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
scripts/build.py   生成 33 个页面（AI_STUDIO=True 时 35）+ sitemap.xml + robots.txt + db.js + library.json + 404.html + _headers + _redirects + _routes.json + 审名回执页
scripts/check_site.py      上线门禁：死链、绝对内链、资源、head、JSON-LD、sitemap、部署文件、审名块接线、AI 面板与库文件
scripts/test-ai.mjs        /api/name 与 /api/review 的测试（node --test，不需要 key）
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
lib/ai-rate-limit.js       两个 AI 接口共享的每日计数、D1 持久化与 90 天旧行清理
functions/api/stats.js     GET /api/stats?token=…：聚合 + leads 明细
db/d1-events.sql           D1 建表语句（events + leads）
db/d1-002-interest.sql     迁移：把旧的 review_click 口径换成 interest_submit，并加 leads 表
db/d1-003-ai-calls.sql     AI 每日限额表（可选；不装则退化为内存限额）
site/              构建产物，这就是要上传的东西
site/assets/data/library.json  AI 与本地兜底共用的裁剪库（build 生成，勿手改）
site/assets/js/ai.js        AI 面板：请求成功用服务端结果，失败退回本地按标签挑
site/assets/js/review.js    已有名字复核：分层报告、复制、重试与不含名字的产品事件
db/schema.sql      名字库表结构 + pick_names() 加权抽样函数（PostgreSQL）
docs/名字库设计.md  字段规范、三层成本结构、到 10–20 万的算式
data/expanded/     展开后的 CSV，列名与 names 表一一对应
```

改数据 → `python scripts/build.py` → 覆盖 `site/`。页面文案在 `scripts/build.py` 的 `PAGES` 里，不散落在 HTML 中。

## 九个页面与目标词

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
3. **付费没接**。付费点设计是「一次性 $3.99–4.99 解锁批量 100 个 + CSV 导出 + 去广告」，表结构（`entitlements`）已经留好，前端只有免费层，没有任何按钮假装能付款。
4. **限额分两层**。普通取名仍然不限次数（纯静态，没有后端）；AI 取名与已有名字复核共享 12 次/网络/天。未配置 D1 时两个接口共用 isolate 内计数，装了 `d1-003-ai-calls.sql` 并绑定 DB 后变成跨 isolate 的同一行每日计数。真抗滥用要靠 Cloudflare 的 rate limiting rule。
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
| 工具区块结构 | 每个 tool 都是「控件 → 1px 发丝线 → 状态行（大写字距）+ Copy all → 结果 → 全宽发丝线 + 说明」 | 九个页面结构一致，换页不会有跳动感；elf 页原先筛选项直接压在卡片上 |
| 清单页 | 带列头（Name / Meaning / Frequency），名字与读法同行 | 参照页要能横向扫读，而不是一堆卡片堆叠 |
| 信任行 | Free · No sign-up · Every name explained | 欧美工具站的转化要素，直接写在标题下 |
| 导航 | Chinese names / Japanese names / Elf names，当前页带下划线 | 短标签在这里有歧义，全称更清楚 |
| 移动端 | 卡片按 200px 自适应，窄屏自动两列 | 单列会让一张卡占满整行，留白过多 |
| 社交分享 | 1200×630 OG 图，`src/templates/og_card.html` 渲染而来 | 之前没有 OG 图，分享出去是空白卡 |
| 本地预览 | `file://` 下脚本把 `dir/` 改写成 `dir/index.html`，线上不生效 | Chrome 打开本地目录会显示目录列表而不是 index.html |

## 现在没有付费：只收集需求

这个站**不卖任何东西**，没有价格、没有购物车、没有跳转支付。`/pricing/` 页现在的定位是"排队表"：列出四个**还没做**的功能，让访客挑一个留下邮箱。

| 计划中的功能 | 值不值得做，看有多少人留邮箱 |
|---|---|
| Bulk export | 一次导出 100 个名字（CSV/PDF），读音和含义都填好 |
| Commercial batch | 商用批量：游戏、品牌、小说用 |
| Name review | 谐音、字辈/家族冲突、场景适配 |
| From your own name | 用你自己现有的名字生成一个中文/日文名 |

入口只有两个，都由 `build.py` 生成：

- **结果区下方**（只在首页 / 日文 / 精灵三个生成器页）：标题带当前那个名字（`data-interest-name` 由 `app.js` 的 `nf:results` 事件填进去），下面就是那个邮箱框。姓氏/精灵名录这类列表页**不放**——那里没有"这一个名字"可问。
- **`/pricing/`**：一条带 `select` 的表单，能记录访客要的是哪一个功能。

三条不能为了转化删掉的文案约束：

1. 谐音只标**明显的**，方言（粤语 / 闽南 / 客家）判不了就说判不了
2. 不承诺"保证没有谐音梗"——任何这样承诺的版本都是骗人的
3. 页面明确写"No payment is connected, no price is set"；没做出来的功能，一分钱都没收

**以后接支付时**：`functions/api/interest.js` 里的写入点就是收单前的位置，`events.kind` 已经留了 `paid`，回执页 `/review/thanks/` 会在有网关时再加回来（现在故意不存在，避免出现一个说明"已付款"却没有付款的页面）。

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

读数据（`STATS_TOKEN` 已配在 Pages 项目的 production + preview 环境变量里）：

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

一次性配置（已经做过，重装环境时照抄）：

```
wrangler d1 create namefolk-events
wrangler d1 execute namefolk-events --remote --file db/d1-events.sql
# 然后在 Pages 项目 Settings → Bindings 里加 D1：变量名 DB；环境变量加 STATS_TOKEN
```

90 天前的数据可以直接删（漏斗只关心一个季度）：`DELETE FROM events WHERE day < date('now','-90 day');`

## AI 取名与已有名字复核：/ai-name-generator/、/name-review/

> **状态：已隐藏（2026-12-17）。** `scripts/build.py` 顶部的 `AI_STUDIO = False` 是唯一开关：它不构建 `/ai-name-generator/` 和 `/name-review/`，也不加导航、页脚、sitemap、首页索引及相关内链，`/about/`、`/privacy/`、`/terms/`、`/pricing/` 与 `/chinese-name-check/` 里指向 AI 功能的段落会回到未上线文案。线上现在没有任何地方提到这两个 AI 工具，两个 URL 都返回 404。`functions/api/name.js` 与 `functions/api/review.js` 仍部署着，但没有 key 时只回 503，不会产生费用。

一句话：**模型只挑，不写。** 它收到的是「编号 + 名字 + 读音 + 释义」的候选清单，返回的是 `{"given": 12, "surname": 3, "why": "..."}`。服务端拿到下标后，**用 library.json 重新组装**名字、读音、释义——模型输出的任何名字文本都不会被采信。所以不可能出现编造的汉字、错的拼音、假的词源。

- 前端：`site/assets/js/ai.js`。成功 → 渲染服务端结果；`503 / 429 / 404 / 502` → 用同一个 library.json 在浏览器里按标签挑 5 个，并在面板顶部**明说**「这些是按标签的库内挑选，模型没读你的需求」。
- 页面本身是静态的：表单、示例结果、五节说明和 FAQ 都在 HTML 里，关掉 JS 也有内容可读。
- 硬约束：`/api/name` 只接受同源请求；body ≤ 4KB；culture / gender / tag 全部白名单；蜜罐字段；12 次/网络/天；上游超时 25s；上游错误信息不外泄。

### 已有名字复核：/name-review/ + POST /api/review

面向已经有中/日/韩名字、想判断是否适合本人使用、虚构角色或品牌的欧美访客。它和生成器共用模型配置、`ai_calls` 每日计数及 12 次/网络/天额度，但**不共用“模型只能选库内名字”的约束**，因为用户输入的名字可能在库外。

- 服务端只把**精确命中的库内姓氏/名字**作为已核验事实返回；库外 writing、用户自报的读音/释义都会明确标成未核验。
- 模型只输出适配判断、优点、注意点和该问母语者的具体问题；不得编造读音、释义、频率、年代、方言谐音结论、商标可注册性或命理判断。
- 家族“必须包含 / 必须避免”的字符由服务端做确定性的子串检查；完整名字有多种姓氏切分时返回候选，不强行拼一个确定答案。
- 前端所有模型文本走 `textContent`，报告分为 checked facts / AI opinion / native-speaker questions；支持复制、重置、失败保留表单和 390px 移动布局。
- pvuv 事件只有 `review_submit` / `review_complete` / `review_error`，属性仅含 culture、use、verdict、matched、error code；**名字、读音、释义、备注、邮箱绝不进入事件**。
- 复核请求体 ≤ 4KB，上游超时 30s、`max_tokens: 900`；无 key 返回 503，页面明确说不可用，不伪造本地 AI 报告。

环境变量（Pages 项目 → Settings → Variables；两个接口共用）：

| 变量 | 必填 | 说明 |
|---|---|---|
| `OPENAI_API_KEY` | 是（否则 503，页面自动退回库内挑选） | secret_text，保存后不可再读 |
| `OPENAI_BASE_URL` | 否 | 默认 `https://api.openai.com/v1`，任何 OpenAI 兼容端点都可以 |
| `OPENAI_MODEL` | 否 | 默认 `gpt-4o-mini` |
| `AI_SALT` | 建议 | 限额哈希的 pepper；不设也能跑，设了更干净 |

**限额**：没有 D1 时是**进程内**的 Map，跨 isolate 不共享，只能挡住随手刷。要真正的每日全站上限，跑一次迁移并绑定 DB：

```
wrangler d1 execute namefolk-events --remote --file db/d1-003-ai-calls.sql
```

有 DB 时按 `(day, ip_hash)` 计数，行里**没有 IP、没有名字、没有需求或复核备注**，只有加盐哈希。`/api/name` 与 `/api/review` 共用同一行计数。真正的抗滥用还是 Cloudflare 面板上的 Rate limiting rule（对 `/api/name`、`/api/review` 限速），代码只能兜底。

**测**：

```
python scripts/build.py && python scripts/check_site.py
node --test scripts/test-ai.mjs        # 29 个用例：生成器约束/限流 + 复核事实边界、歧义切分、家族字、清洗、文化提示、错误处理与跨接口共享额度
```

改了任何页面内容之后，再同步一次每页日期（否则 sitemap 会声称这些页面没变）：

```
python scripts/lastmod.py    # 重写 src/data/lastmod.json
python scripts/build.py      # sitemap 与页脚改用新日期
```

没有真 key 时，`wrangler pages dev site` 能跑通生成器的 503 → 本地兜底；复核页则显示 AI 未配置。真实调用要等 Pages 上配了 `OPENAI_API_KEY`，并分别对 `/api/name` 和 `/api/review` 做一次真实 provider 验收；在那之前，**不要**在页面或 README 里声称模型已经跑通。

### 上线清单（做完之后）

```
1. scripts/build.py 顶部：AI_STUDIO = False  →  True
2. scripts/check_site.py 顶部：AI_STUDIO = False  →  True   （两处必须一致，门禁会报错）
3. Pages → Settings → Variables：加 OPENAI_API_KEY、AI_SALT（可选 OPENAI_MODEL / OPENAI_BASE_URL）；确认 D1 已执行 `db/d1-003-ai-calls.sql`
4. 确认 90 天 `ai_calls` 清理与隐私文案一致：D1 计数成功后，每个 isolate 每天首次请求会自动删除旧行；它不是独立定时器，若无 AI 流量，旧行会等下一次请求。需要空闲时也按时删除，可把 `db/d1-003-ai-calls.sql` 里的 DELETE 接到外部计划任务
5. python scripts/build.py && python scripts/check_site.py && python scripts/linkgraph.py && node --test scripts/test-ai.mjs
6. 提交并 push。环境变量只对新部署生效，所以第 3 步和第 6 步必须一起做
7. 上线后分别从 `/ai-name-generator/` 与 `/name-review/` 发一次真实请求，确认 200、报告分层正确、 analytics 无名字，并检查移动布局
```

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
