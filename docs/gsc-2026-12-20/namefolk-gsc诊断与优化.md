# namefolk.app — GSC 诊断与优化方案

- 数据日期：2026-12-20（GSC 最近更新约 3 小时前）
- 数据区间：效果报告「过去 3 个月」，实际有数据为 2026-11-30 至 2026-12-17（站点 12-01 上线，共 18 天）
- 原始导出：同目录 `网页.csv`、`查询数.csv`、`图表.csv`、`设备.csv`、`国家_地区.csv` 等

---

## 1. 结论先说

| 指标 | 数值 | 判断 |
| --- | --- | --- |
| 点击 / 展示 | 8 / 3,257 | 极低 |
| CTR | 0.2% | **最大漏损点**：已进首页（pos 8–15）的页面也几乎不产生点击 |
| 平均排名 | 42.4（12-01 为 23.9，12-15 最差 64.2，12-17 回到 40.7） | 新站蜜月期回落，仍在波动 |
| 已编入索引 | 32 / 41 个已知网址 | 健康（9 个未编入中 6 个是重定向/规范合并的噪声） |
| 站点地图 | 33 个 URL，0 错误，12-18 最后一次读取 | 健康 |
| 外链 | 14 条（基本是目录徽章、GitHub、站点互链） | **头部词上不去的根因** |
| 核心网页指标 | 数据不足，暂无评级 | 无法评估，暂不处理 |

**一句话：技术层和收录层没有硬伤；当前卡点是 (1) 首页位置的 CTR 几乎为零，(2) 标题/描述普遍超长且措辞没对上 SERP 竞争格局，(3) 外链太少导致头部词卡在第 6–8 页。**

---

## 2. 页面 Top 15（按展示）

| 页面 | 点击 | 展示 | CTR | 平均排名 |
| --- | ---: | ---: | ---: | ---: |
| /elf-on-the-shelf-names/ | 4 | 537 | 0.74% | 15.0 |
| /japanese-name-converter/ | 2 | 487 | 0.41% | 27.5 |
| /chinese-last-names/ | 1 | 471 | 0.21% | 41.8 |
| /japanese-last-names/ | 1 | 119 | 0.84% | 58.2 |
| /japanese-girl-names/ | 0 | 242 | 0% | 65.6 |
| /chinese-boy-names/ | 0 | 242 | 0% | 73.7 |
| /（首页） | 0 | 239 | 0% | 43.1 |
| /chinese-girl-names/ | 0 | 142 | 0% | 69.2 |
| /japanese-boy-names/ | 0 | 120 | 0% | 74.3 |
| /japanese-names/ | 0 | 115 | 0% | 24.4 |
| /japanese-name-generator/ | 0 | 89 | 0% | 36.7 |
| /your-name-in-chinese/ | 0 | 87 | 0% | 63.5 |
| /korean-female-names/ | 0 | 62 | 0% | 53.5 |
| /chinese-name-check/ | 0 | 59 | 0% | 16.2 |
| /chinese-names/ | 0 | 47 | 0% | 53.7 |

### 按主题（可归类的 650 条查询，占全部展示的 48%；其余 52% 为匿名长尾）

| 主题 | 查询数 | 展示 | 点击 | 平均排名 |
| --- | ---: | ---: | ---: | ---: |
| 中文名 | 65 | 788 | 3 | 39.8 |
| Elf on the Shelf | 155 | 787 | 4 | 19.9 |
| 日文名 | 121 | 406 | 1 | 35.7 |
| 韩文名 | 7 | 45 | 0 | 56.8 |
| 其他 | 302 | 165 | 0 | 19.6 |

设备：移动端展示 1,399、平均排名 29.6；桌面端 1,826、平均排名 52.8（移动端排名明显更好，但 CTR 同样 0.2%）。  
国家：美国 972 展示（排名 38.6），其后是日本 224、菲律宾 169、英国 169、印度 141、澳大利亚 110、巴西 107、加拿大 109（加拿大 3 次点击，CTR 2.75%）。

---

## 3. 诊断：四个问题，按影响排序

### P0-1　首页位置的 CTR 漏损（最值得马上修）

- `chinese surname`：**127 展示、0 点击、平均排名 9.81** —— 全站展示量最大的单条查询，已经进了 Google 第一页底部却一个点击都没有。
- `elf-on-the-shelf-names`：537 展示 / 4 点击（0.74%）。但拆开看，几十条长尾都排在 7–10 位且 0 点击：
  `elf on the shelf namen`（12 展示，8.6 位）、`elf shelf names`（8，8.2）、`namen voor elf on the shelf`（7，8.7）、`elf on the shelf character(s) names`（12，9.5–9.8）、`elf on the shelf name ideas`（5，7.8）、`elf on the shelf friends names`（5，9.8）、`names for elf on the shelf`（4，9.8）。
  典型位置 8–10 的合理 CTR 是 2–4%，这一页至少应拿到 12–18 次点击。
- `japanese-name-converter`：487 展示 / 2 点击（0.41%）。其中约 80 次是 `…myjapanname` 品牌导航词（排 48–92 位，价值低）；真正可拿的通用词 `japanese name converter` 只排 7.5 位、只有 2 次展示，说明标题没有覆盖到这个说法。
- `chinese-name-check` 排 16.2 位 / 59 展示 / 0 点击；`wood-elf-names` 排 22.0 位 / 26 展示 / 0 点击；`japanese-names` 排 24.4 位 / 115 展示 / 0 点击。

**原因判断（对照 SERP 实证）：**

1. **meta description 太长被截断**：改前全站 20+ 个页面 description 超过 160 字符（最长 212）。移动端约 120 字符即截断，`elf-on-the-shelf-names` 194 字符、`chinese-last-names` 180 字符、`japanese-name-converter` 173 字符全部被截。
2. **标题没有对上 SERP 上的赢家写法**：
   - `elf on the shelf names` 的首页结果清一色是「90 Best Elf on the Shelf Names…」「109 Best…」「The Ultimate Guide…」——都有 Best / 具体数字 / 口语化钩子；我们的标题是 "…150+ Ideas for Your Christmas Elf"，没有 Best / Cute / Funny 这些用户真正在找的词。
   - `chinese surname` 的首页结果：China Travel「50 Most popular Chinese Surnames/Family Names with Meanings」、wikiHow「55+ Most Common Chinese Last Names & Their Meanings」、Firstcry「100+ …」、Wikipedia、Instagram/YouTube 短视频。我们的标题 63 字符带双关键词堆叠，竞争不过这种「数字 + Meanings」的写法。
   - `japanese name converter` 的首页结果标题全部是 "Japanese Name Converter" 开头 / "My Name in Japanese"，我们的旧标题是 "Your Name in Japanese — Katakana Converter"（短语被拆开）。
3. **缺少直答句 / FAQ 承接**：`chinese surname` 的问法很可能是「surname 用中文怎么说」，页面没有一句直接回答（姓 xìng）；`-san`、Elf 男孩/女孩/搞笑/两个朋友的名字等长尾，都没有对应的问答段落。

### P0-2　头部词卡在第 6–8 页，根因是权重不够

| 查询 | 展示 | 排名（对应页面） |
| --- | ---: | ---: |
| japanese female names | 30 | 76.0（/japanese-girl-names/，65.6） |
| chinese surnames | 28 | 75.4（/chinese-last-names/，41.8） |
| chinese last names | 26 | 75.9 |
| chinese male names | 26 | 80.3（/chinese-boy-names/，73.7） |
| japanese girl names | 25 | 69.6 |
| chinese name generator | 23 | 78.8（首页，43.1） |
| chinese names for men | 22 | 81.9 |
| japanese name generator | 22 | 80.1 |
| japanese surnames | 21 | 73.7 |

这些都是月搜索量几千到几万的主词，页面内容（100+ 名字、读音、含义、FAQ、JSON-LD）并不差；但 GSC「链接」报告只有 **14 条外部链接**，引用域几乎为零。3 周新域名硬冲这些词不现实，**这一层不是本轮改代码能解决的**，详见第 5 节。

### P1　排名回落的时间线与改版的关系（需要继续观察，不建议再大改）

- 展示：12-07 峰值 440 → 12-10 203 → 12-11 113 → 12-17 95。
- 平均排名：12-08 31.1（最好）→ 12-11 44.3 → 12-15 64.2 → 12-16 33.9 → 12-17 40.7。
- 12-11 15:57 有一组大改版（"Redesign the surface as a printed reference…"）。GSC 有 1–2 天延迟，12-12 到 12-15 的排名走差**与改版时间吻合**；12-16 又回到 33.9，说明更像新站重新评估期的震荡而非站点被惩罚。12-18 线上已部署 AI 第二意见功能，12-19 本地还有 5 个提交待推。
- **建议：本轮只改 meta / FAQ / 描述，不动模板、URL、内链结构**，避免再引入变量；用 2 周数据确认 12-16 的回升是否站稳。

### P2　索引与站点地图：小问题，顺手处理

- 未编入索引的 9 个网址：3 个「网页会自动重定向」（`http://www.`、`https://www.`、`http://` 三个变体 → 正常）、3 个「备用网页（有适当的规范标记）」（正常）、**2 个 404**、**1 个「已发现 – 尚未编入索引」**。
- 已编入 32 / 站点地图 33：站点地图里的 33 个 URL 基本都在，差的 1 个就在上面「已发现 – 尚未编入索引」里。
- 站点地图里全部 33 个 lastmod 都是 2026-12-18：因为 12-18 的提交改了全站 footer 徽章，符合仓库的 lastmod 生成规则，不是 bug。
- 2 个 404 目前无法在界面上点开确认具体 URL（GSC 的未编入索引明细是懒加载且有反爬），推测是已下线的 `/review/thanks/`、`/ai-name-generator/` 之类旧地址；**待办**：下次用 GSC「网址检查」确认后，在 `_redirects` 加 301 或忽略。

### P3　有展示、没页面 / 没内容的意图（下轮内容选题）

| 查询 | 展示 | 排名 | 现状 |
| --- | ---: | ---: | --- |
| liyue name generator | 5 | 35.2 | 无对应页（《原神》璃月，中文名生成器被顺带展示） |
| wuxia name generator | 4 | 32.8 | 无对应页 |
| what does -san mean in japanese after a name | 3 | 8.0 | 无直答（本轮已补 FAQ） |
| night elf names | 5 | 20.2 | 有页，排名尚可 |
| my name in japanese / hiragana / katakana + myjapanname | ~83 | 48–92 | 竞品品牌导航词，放弃 |

---

## 4. 本轮优化（已改完，待 Review 后上线）

改动只涉及 `scripts/build.py` 及重建后的 `site/`（22 个 HTML 页面）。`check_site.py`、`linkgraph.py`、`node --test`（43 项）全部通过。

### 4.1 标题重写（7 页：核心 4 页 + 3 个超 60 字符的标题）

| 页面 | 改前 | 改后 | 理由 |
| --- | --- | --- | --- |
| /elf-on-the-shelf-names/ | Elf on the Shelf Names — 150+ Ideas for Your Christmas Elf | **Elf on the Shelf Names: 150+ Best Cute & Funny Ideas (2026)** | 对齐 SERP 赢家「数字 + Best + Cute/Funny」；加年份提升季节词点击率（**注意：2027 年需改年份**） |
| /chinese-last-names/ | Chinese Surnames: 109 Common Last Names With Pinyin and Meaning（63 字符） | **Chinese Surnames: 109 Common Last Names With Meanings**（53） | 精简到移动端不截断；保留 Surnames + Last Names + Meanings 三关键词 |
| /japanese-name-converter/ | Your Name in Japanese — Katakana Converter, 150 Checked Names | **Japanese Name Converter — Your Name in Katakana (150 Names)** | 把 SERP 通用词 "Japanese Name Converter" 放到最前 |
| /chinese-name-check/ | How to Check a Chinese Name — The Three Tests | **Chinese Name Check — The Three Tests Before You Commit** | 对齐 URL / 查询词的短语顺序 |
| /japanese-girl-names/ | Japanese Girl Names — 165 Names With Kanji, Reading and Meaning（63） | **Japanese Girl Names — 165 Names, Kanji, Reading & Meaning**（58） | 原题超 60 字符 |
| /japanese-girl-name-generator/ | …— Female Names in Kanji with Meanings（66） | **Japanese Girl Name Generator — Names in Kanji and Romaji**（59） | 原题 66 字符会被截 |
| /korean-name-generator/ | …— Full Names in Hangul and Romanization（61） | **Korean Name Generator — Full Names in Hangul & Romanization**（59） | 原题 61 字符 |

### 4.2 描述重写 / 压缩到 ≤155 字符（21 页）

重点 3 页的前后对比：

- **/chinese-last-names/**  
  改前：*Chinese surnames: the 109 most common, with pinyin, meaning, frequency rank, and the English spellings people actually meet (Lee, Chang, Wong). The same list as Chinese last names.*（180）  
  改后：*109 Chinese surnames ranked by how common they are — with characters, pinyin, meaning and the English spellings you actually see (Lee, Chang, Wong).*（148）
- **/elf-on-the-shelf-names/**  
  改前 194 字符（截断）。改后：*150+ Elf on the Shelf names — cute, funny and magical — with meanings, boy and girl ideas, and how to pick one your child can actually shout.*（141）
- **/japanese-name-converter/**  
  改前 173 字符。改后：*Type your name and get the exact katakana Japanese uses, from 150 checked names — plus the five rules that decide the spelling.*（132）

其余 18 个页面只做「去冗 + 压到 155 以内」，关键词与语义不变（chinese-names、your-name-in-chinese、japanese-names、japanese-girl-names、japanese-boy-names、japanese-girl-name-generator、your-name-in-korean、korean-female-names、korean-male-names、korean-names、korean-female-name-generator、korean-male-name-generator、korean-name-generator、nonbinary-names、dark-elf-names、wood-elf-names、high-elf-names、night-elf-names）。复核后：除 about / pricing / privacy 三个法律说明页外，全站 description ≤155、title ≤60。

### 4.3 新增 FAQ / 直答句（3 页 6 条）

- **/chinese-last-names/**
  - 首段 lead 第一句改为直答：「**In Chinese, surname is 姓 (xìng).** …」——直接承接 `chinese surname` 的翻译意图，也给 snippet / AI Overview 一个可摘取的答案。
  - 新增 FAQ：`How do you say 'surname' in Chinese?`（姓 xìng / 姓氏 xìngshì）
  - 顺手修复一处 HTML 错标签：section 末尾的 `</li>` 改为 `</p>`。
- **/elf-on-the-shelf-names/** 新增 4 条 FAQ，逐条对应 GSC 里的零点击长尾，答案里的名字全部来自 150 个名字的库（已核对）：
  - `What are good boy Elf on the Shelf names?` → 对应 elf on the shelf boy names
  - `What are cute Elf on the Shelf names for a girl?` → 对应 …girl names
  - `What are funny Elf on the Shelf names?` → 对应 …funny / character names
  - `What should we name two Elf on the Shelf friends?` → 对应 …friends names
  - 同时把原 FAQ 里不在库中的举例（Kevin / Suzy）换成库内真实存在的名字（Pete / Toby / Maisie）。
- **/japanese-names/** 新增 FAQ：`What does -san mean after a Japanese name?` → 对应 `what does -san mean in japanese after a name`（原本排 8 位、3 次展示、0 点击）。
- **/japanese-names/** 描述改为提到 `-san`，与新增 FAQ 呼应。

> 说明：这些页面的 FAQ 会同时出现在页面「Questions」区和 FAQPage JSON-LD 里（JSON-LD 自动剥离 HTML 标签，已验证）。

### 4.4 本轮明确不改的东西

- 不改 URL、模板、CSS、内链结构、footer（避免再次触发全站重排）。
- 不新增页面（wuxia / liyue 留给下一轮）。
- 不改 `about` / `pricing` / `privacy` 三个说明页（不参与自然搜索）。

---

## 5. 上线步骤

1. `git add` + 提交本轮改动（`scripts/build.py`、`site/`、`docs/gsc-2026-12-20/`）。
2. 按仓库约定跑 `python scripts/lastmod.py` → `python scripts/build.py` → 提交一条 "Record the December 20 build dates"。
3. `git push origin main` → GitHub Actions 自动执行 build / check_site / 测试 / enabled-AI-STUDIO 构建门禁 / 部署 Cloudflare Pages。
4. 部署后：GSC 重新提交 `sitemap.xml`；对 `/elf-on-the-shelf-names/`、`/chinese-last-names/`、`/japanese-name-converter/` 用「网址检查 → 请求编入索引」催一次抓取。
5. 观察窗口：上线后第 7 / 14 / 28 天回看 GSC（页面级 CTR、`chinese surname` 是否出点击、elf 页 CTR 是否到 2%+）。

**注意：本地 main 目前领先 origin/main 5 个提交（12-19 的 AI 工具改动：匿名付费额度、AI 工具菜单等），push 时会一并上线。** 已在本机跑过 `node --test scripts/test-ai.mjs scripts/test-payments.mjs`，43 项全过；如不想带上这批提交，需要在 push 前处理（cherry-pick / 分支），请 review 时确认。

---

## 6. 验收标准（建议写进下次复盘）

| 指标 | 基线（12-17） | 2–4 周目标 |
| --- | ---: | ---: |
| 全站 CTR | 0.2% | ≥ 0.6% |
| /elf-on-the-shelf-names/ CTR | 0.74%（537 展示 / 4 点击） | ≥ 2%（同位置约 10+ 点击） |
| `chinese surname` | 127 展示 / 0 点击 | 出现点击，CTR ≥ 1% |
| 改过 description 的页面 | 0 点击 | 至少 3 个页面破零 |
| 平均排名 | 42.4 | 不再继续恶化（< 45），看 12-16 回升能否站稳 |

---

## 7. 下一步（本轮之外，按优先级）

1. **外链（最高杠杆）**：目前仅 14 条外部链接。目标：4 周内新增 10–20 个引用域。
   - Elf 页：Pinterest（竞品 109 Best… 的 Pinterest 结果就在首页）、圣诞/育儿清单类博客的 roundup、Reddit r/elfontheshelf（遵守版规）。
   - 工具页：IndieHackers / Product Hunt / GitHub awesome-list / 独立站导航（已有 5 个徽章目录）。
   - 内容型：`chinese-last-names` 和 `japanese-names` 这类信息页更适合被教育/文化类站点引用。
2. **新页面选题**：`wuxia name generator`（可顺带覆盖 liyue）、`-san / -kun / -chan` 日文敬称专题（本轮先用 FAQ 接住）。
3. **索引清理**：确认 2 个 404 URL 后加 301；对「已发现 – 尚未编入索引」的 1 个 URL 请求编入索引。
4. **复盘节奏**：上线后第 7 天先看抓取与展示是否恢复，第 14 天看 CTR，第 28 天决定是否进入下一轮内容/外链。