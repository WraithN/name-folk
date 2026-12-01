# Namefolk

`namefolk.app` 的第一批站点：一个不调用模型的取名工具 + 一套名字库地基。

## 直接打开

```
site/index.html          ← 双击即可，纯静态，file:// 下所有功能正常
```

不需要 `npm install`，不需要启服务。名字数据已经内联进 `site/assets/js/db.js`，所以本地打开和线上部署行为一致。

## 目录

```
src/data/          名字种子库（人工整理，带 gloss）：chinese.json / japanese.json / elf.json
src/templates/     页面模板（单文件，token 替换）
scripts/build.py   生成 9 个页面 + sitemap.xml + robots.txt + db.js + 404.html + _headers + _redirects + _routes.json + 审名回执页
scripts/check_site.py      上线门禁：死链、绝对内链、资源、head、JSON-LD、sitemap、部署文件、审名块接线
scripts/expand_library.py  把种子库展开成可入库的 CSV（26,877 行）
functions/api/event.js     POST /api/event：漏斗埋点（3 个计数，无 cookie / 无 IP）
functions/api/stats.js     GET /api/stats?token=…：按天按类型的聚合数
db/d1-events.sql           D1 建表语句（events）
site/              构建产物，这就是要上传的东西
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
4. **限额只在库里**。匿名 3 次/天、登录 10 次/天记在 `usage_quotas`，但这批页面是纯静态，没有后端，所以限额还没生效——目前只限制 AI 兜底层，而 AI 兜底层也还没接。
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

## 付费钩子（页面已做，交易未接）

- `/pricing/` 页：Free / Name Pack $4.99 / Studio $24 三档，全部写明「Opening soon」，并有一段说明为什么不做订阅制。页尾有 mailto 早鸟名单（$3.99），不收表单、不建账号。
- 三个生成器页（首页、日文、精灵）的结果区下面各有一条 `.pitch` 竖条：一句话说清「要 100 个就走 Name Pack」，链到 `/pricing/`。
- 页脚有 Pricing 入口；导航保持三条文化线不塞第四个入口。
- **没有**接支付，没有订单页，没有下载交付。钩子只负责把意图提前标出来，交易等流量跑起来再补。

## 收费钩子：审名（$6）× 导出（$4.99 / $24）

付费被拆成两类，不是两个档位：

| 卖的东西 | 为什么能收费 | 现在能不能买 |
|---|---|---|
| **导出**（Name Pack / Studio） | 文件活：按列拼好、PDF、商用授权 | 不能，页面写 Opening soon |
| **审名**（$6 / 一个名字） | 判断活：谐音、字辈与已有名字冲突、场景适配 | **能**，走邮件，人工 24 小时内回 |

审名块挂在**三个生成器页的结果区下方**（首页 / 日文 / 精灵），标题里带当前那个名字（`data-review-name` 由 `app.js` 的 `nf:results` 事件填进去），而不是一个通用定价页。列表类页面（姓氏、精灵名录）不放——那里没有"这一个名字"可审。

三条硬约束写进文案，不要为了转化删掉：

1. 谐音只标**明显的**，方言（粤语 / 闽南 / 客家）判不了就说判不了
2. 不承诺"保证没有谐音梗"，漏一次就是退款加差评
3. 前 20 单人工交付，**先看答案再付钱**——这也是为什么不接支付网关也能收钱

`scripts/build.py` 里 `REVIEW_MAILTO` / `WAITLIST_MAILTO` 两个常量就是全部入口，换成 Lemon Squeezy 链接只需要改这里；接上网关后把回跳地址指到 `/review/thanks/`，那页会记一条 `paid` 事件。

## 埋点：/api/event（无 cookie、无 IP、无账号）

只回答一个问题：看到名字的人里，多少个点了审名，多少个付了钱。

| 字段 | 存什么 |
|---|---|
| `kind` | `generate` / `review_click` / `review_waitlist` / `paid`，白名单之外一律 400 |
| `path` | 当前页面路径，截断 64 字符 |
| `name` | 名额（**来自我们自己的名字库，不是用户输入**），截断 24 字符 |
| `culture` | `zh` / `ja` / `elf` |

**不存**：IP、User-Agent、Referer、cookie、session id，任何可以把两次访问串成一个人的东西。没有 D1 绑定时接口直接回 204 并把事件丢掉——计数坏了不能连累页面。

读数据（`STATS_TOKEN` 已配在 Pages 项目的 production + preview 环境变量里）：

```
curl "https://name-folk.pages.dev/api/stats?token=<STATS_TOKEN>"
```

或者直接在 Cloudflare 控制台的 D1 里跑 SQL：

```sql
SELECT day, kind, COUNT(*) n FROM events GROUP BY day, kind ORDER BY day DESC;
SELECT name, COUNT(*) n FROM events WHERE kind='review_click' GROUP BY name ORDER BY n DESC LIMIT 20;
```

第二条是最有用的：它告诉你**哪些名字让人愿意掏钱**，而不是哪些页面有流量。

一次性配置（已经做过，重装环境时照抄）：

```
wrangler d1 create namefolk-events
wrangler d1 execute namefolk-events --remote --file db/d1-events.sql
# 然后在 Pages 项目 Settings → Bindings 里加 D1：变量名 DB；环境变量加 STATS_TOKEN
```

90 天前的数据可以直接删（漏斗只关心一个季度）：`DELETE FROM events WHERE day < date('now','-90 day');`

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

`CF_ANALYTICS_TOKEN` 留空时不会输出任何统计脚本（零跟踪）；填了 Cloudflare Web Analytics 的 token 后会多一个 `static.cloudflareinsights.com` 的 beacon，`_headers` 里的 CSP 已经放行它。
