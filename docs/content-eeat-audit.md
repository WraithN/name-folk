# Namefolk 内容审查：EEAT · 英文地道度 · AI 味

审查日期：2026-12-13
审查对象：`site/` 下 35 个英文页面 + 文案源 `scripts/build.py` 的 `PAGES` + 模板 `src/templates/page.html`
方法：全站正文抽取与量化分析（1,847 句 / 31,535 tokens）+ 六类 AI 套话筛查 + 逐页人工抽查 + EEAT 四维评分

---

## 一句话结论

**文案本身写得很好，AI 味极低（明显人工精写）；真正要修的不是"写得像不像人"，而是两处一致性硬伤（AI 页面状态、"三个库 vs 四个库"）和面向美国市场却混用英式拼写。**

## 修复记录（2026-12-13）

| 项 | 状态 | 改动 |
|---|---|---|
| 硬伤 2：三个库 vs 四个库 | ✅ 已修复 | 源文案与模板 footer 统一为四个库（含 Korean）；FAQ 问句 "or three?" → "or four?" |
| 英文地道度：英美拼写混用 | ✅ 已修复 | 全站统一美式：romanization / romanized / center / color / behavior / license；数据文件释义里的 colour/centre/grey 一并改；专有名词 Revised Romanization / McCune-Reischauer 保留 |
| 硬伤 1：AI studio 状态矛盾 | ⬜ 未处理（本轮未授权） | README 已隐藏 vs 代码/产物仍显示，需用户决定最终状态 |

改动文件（源）：`scripts/build.py`、`src/templates/page.html`、`src/data/{japanese,japanese-given-extra,korean,nonbinary,elf-shelf}.json`、`scripts/export_surnames.py`、`scripts/annotate_shelf.py`。
已执行 `python scripts/build.py` 重建 `site/`，`python scripts/check_site.py` 门禁通过（34 页 / 1755 链接 / 87 JSON-LD）。构建产物中英式拼写与"三个库"表述已清零。

> 注：`git status` 中 README.md、functions/api/name.js、scripts/check_site.py、scripts/test-ai.mjs、site/assets/css/site.css 等文件的 M 状态为工作区原有改动，与本轮文案修改无关。

---

## 二、EEAT 四维评分

| 维度 | 评分 | 判断 |
|---|---|---|
| Experience 经验 | 4.0 / 5 | 一手细节密集，但无署名作者 |
| Expertise 专业 | 4.5 / 5 | 领域知识准确具体，但无来源引用 |
| Authoritativeness 权威 | 2.5 / 5 | 最弱项：无署名、无外部引用、无 sameAs |
| Trust 可信 | 3.5 / 5 | 透明度高，但有一处"内容与实际不符"硬伤 |

### Experience（经验）4.0
加分证据：正文中出现大量只有真正做过才会写的细节。
- "The doll arrives on the first of December and needs a name by breakfast."
- "survives a 6 a.m. shout" / "The elf gets named once and discussed daily for three weeks."
- "a name that is clean in Beijing can be a joke in Guangzhou"
- 用 史珍香 作为"没查谐音"的反例；用 阳菜 = Hina 讲 nanori；用 ㅓ → eo / ㅡ → eu 讲韩文罗马字的真实误读。

扣分：没有任何署名或"谁在维护、依据什么"的第一人称经验陈述。工具站可豁免，但补一段会明显加分。

### Expertise（专业）4.5
加分证据：领域知识不仅准确，而且具体到极少站点会写的层面。
- 日：nanori（只用于名字的读音）、阳菜不是从汉字推得出的读音。
- 韩：McCune-Reischauer vs Revised Romanization、dollimja（돌림자）对应中文字辈、固有词名（하늘/슬기/봄/별）自 1990 年代增长。
- 中：字频加权（王李张 vs 韦薛）、声调不是装饰（mǎi 买 / mài 卖）、护照名不要去掉空格。
- 明确设边界："Where a judgement needs a native speaker, the page says so and stops."

扣分：关键数据没有出处。109 个姓氏的频次、韩文前 20 姓氏排序、"2005 年书和玩偶同时上市"都没有引用来源。

### Authoritativeness（权威）2.5 —— 最弱
已有：Organization / WebSite / WebApplication 结构化数据；GitHub 上 CC BY 4.0 开源数据（仅 chinese-last-names 页提了一次）。
缺失：无作者或团队署名、无外部引用链接、无 Organization.sameAs、无第三方背书、无引用来源。
缓解因素：取名工具不属于典型 YMYL（不涉及健康/财务），Google 对此类页面的 Authoritativeness 要求相对宽松，所以这是"加分项缺失"而非"致命违规"。

### Trust（可信）3.5 —— 有一处硬伤
加分证据（这部分做得很扎实）：
- Privacy 页逐条说明存什么/不存什么（不存 IP、无 cookie、无 session）、90 天删除、可邮件申请删除。
- Terms 页明说 "The data is checked by hand and will still contain mistakes"、不提供商标/法律意见。
- 明确区分"已实现"和"规划中"："No payment is connected, no price is set"。
- Elf on the Shelf 页有商标与非关联声明："not affiliated with or endorsed by them"。
- 每页 canonical / og / twitter card / BreadcrumbList / FAQPage 完整，404 noindex。

硬伤 1 —— AI 页面状态自相矛盾（P0）：
`README.md:165` 明确写 AI 页面已于 2026-12-11 隐藏，唯一开关是 `AI_STUDIO=False`，"线上现在没有任何地方提到 AI，/ai-name-generator/ 返回 404"。
但 `scripts/build.py:33` 是 `AI_STUDIO = True`，且构建产物 `site/` 的首页、About、Privacy、Terms、footer、导航、结构化数据、sitemap 里全都还在描述并链接 AI studio。
→ 结果：README 声称的线上状态与实际构建产物不一致。用户点击"AI name generator"会得到一个 README 说应该 404 的页面。这直接违反 Trust 的"内容与实际相符"。

硬伤 2 —— "三个库"与"四个库"不一致（P0）：
- 站点实际有韩文系列 7 个页面，且在导航与 sitemap 中。
- 但 `site/about/` 的 lead 和正文说 "Chinese names, Japanese names and elf names"（三个）；`src/templates/page.html:87` 的每页 footer 也说三个；`build.py:905` 与 `:2633` 同样漏掉 Korean。
- 而 meta description（`build.py:2630`）和 FAQ 答案（`build.py:2670`）说 "four libraries — Chinese, Japanese, Korean and elf"。
- 更明显的是 FAQ 问题本身："Is Namefolk a single tool or three?" 答案却说 four libraries —— 问题与答案数量直接冲突。

---

## 三、英文地道度

### 优点（整体 8.5 / 10）
- 搭配自然、有节奏：`fall over`、`reads as a joke`、`stands out`、`lived-in`、`a punchline`、`the school run`、`said it forty times`。
- 长短句错落：平均句长 17.7 词，标准差 11.4，CV = 0.64（见下方 AI 味一节）。
- 文化表述准确：Hepburn、Revised Romanization、nanori、dollimja、字辈、字频加权、声调。
- 对美国读者做过真实本地化判断："English searches for Korean names use male and female; 'boy names' and 'girl names' are almost never typed for Korean, unlike Chinese and Japanese." —— 这是懂目标市场的编辑才会写的话。

### 问题 1 —— 英式/美式拼写混用（P1，最影响"地道"）
README 的目标关键词表全部标注"美国"，但正文混用两套拼写：

| 词 | 英式出现 | 美式出现 | 建议 |
|---|---|---|---|
| romanisation / romanization | 27 | 11 | 统一 `romanization` |
| romanised / romanized | 18 | 8 | 统一 `romanized` |
| centre / center | 4 | 0 | 统一 `center` |
| colour / color | 7 | 0 | 统一 `color` |
| behaviour / behavior | 3 | 0 | 统一 `behavior` |
| licence / license | 4 | 0 | 名词与动词均用 `license` |

即使不纠结英美体系，同一个站里 romanisation 与 romanization 并存本身就是编辑失误。改 `build.py` 源文案后重建 `site/`。

### 问题 2 —— 模板句密度偏高（P2，属站群痕迹，不是 AI 味）
- "from checked libraries" / "checked libraries" 约 35 次（几乎每页 footer + 多处 lead）。
- "gloss the characters" 34 次。
- "Free / No sign-up / Every name explained" 每页重复。
- "defensible combination" 2 次、"reading people actually use" 3 次。

footer 的品牌句可以保留；正文 lead 里的重复建议做同义替换，避免整站读起来像同一个模子。

### 问题 3 —— 个别待核实
- `chinese-last-names` 页："one name, four romanisation systems" —— 需确认四个拼写体系的说法有依据。
- "Is Namefolk a single tool or three?"（见 EEAT 硬伤 2）。

---

## 四、AI 味检测

结论：**极低。明显是人工精写或深度改写，不是 AI 生成。**

量化证据（1,847 句、31,535 tokens）：
- 句长变异系数 CV = 0.64。AI 生成文本通常 CV < 0.5（句子长度过于工整）；这里长短句交错明显。
- 六类 AI 套话零命中：`delve`、`leverage`、`seamless`、`robust`、`game-changer`、`tapestry`、`navigate`、`in conclusion`、`it is worth noting`、`world of`… 唯一命中是专有名词 "World of Warcraft"，不算套话。
- 重复三词开头几乎全是站点模板（"skip to content" 34 次、footer 句 34 次、导航 "free no sign-up" 11 次），正文没有机械重复。
- 一手经验信号密集：具体数字（109 / 165 / 166 / 69 / 74）、具体反例（史珍香、Elfis）、具体场景（6 a.m. shout、fruit bowl、school run）。

需要区分的两件事：
- **AI 味低 ≠ 无模板化风险**。全站共用段落骨架（What makes X work → How this generator picks → FAQ → Go deeper），这属于"模板化生产"，不是 AI 句法，但可能被 Google 的 scalable content 判定为边际质量风险。好在很多页已有独有段落（Korean 的罗马字冲突段、Elf on the Shelf 的传统与商标段），保住这些即可。

---

## 五、修复清单（按优先级）

### P0 —— 上线前必须处理
1. **统一 AI studio 的最终状态**。
   - 若按 README 已隐藏：把 `scripts/build.py:33` 改回 `AI_STUDIO = False`，重建整个 `site/`，并确认首页 index-grid、About FAQ/正文、Privacy、Terms、footer、导航、JSON-LD、sitemap 中 AI 引用全部消失，`/ai-name-generator/` 返回 404。
   - 若决定保留：更新 README 的"已隐藏"说明，并确认 `/api/name` 可用、环境变量已配。
   - 两者只能选其一，当前 README 与代码/产物各说各话。

2. **统一"三个库"还是"四个库"**。既然韩文 7 页已在导航与 sitemap，建议全部改成四个（Chinese / Japanese / Korean / elf）。
   涉及位置：`src/templates/page.html:87`、`scripts/build.py:905`、`:2630`、`:2633`、`:2640`、`:2670`，以及 About 页 lead 与 Terms 页首段。
   同时把 FAQ 问句 "Is Namefolk a single tool or three?" 改成 "...or four?"。

### P1 —— 地道度
3. **统一美式拼写**（目标市场美国）。批量替换后重建：
   `romanisation→romanization`、`romanised→romanized`、`centre→center`、`colour→color`、`behaviour→behavior`、`licence→license`。
   注意 `build.py` 里部分文案是字符串拼接，替换后跑 `python scripts/build.py && python scripts/check_site.py` 验证。

### P2 —— 加分项，可选
4. **补作者/来源**：About 页加一段"谁在维护、依据什么数据"；字频数据、韩文前 20 姓氏、Elf on the Shelf 2005 由来给出处；Organization schema 加 `sameAs`（GitHub）。
5. **降低模板句密度**：footer 品牌句保留，正文 lead 中的 "from checked libraries" / "every name explained" 做同义替换。

---

## 六、不要动的部分

- FAQPage / BreadcrumbList / Organization / WebSite / WebApplication 结构化数据完整且格式正确。
- canonical / og / twitter card / robots / 404 noindex 配置齐全。
- 关掉 JS 后正文仍可读（SSR 首屏 + 静态 FAQ），这是正确的做法。
- 所有"克制型表述"都是加分项，保持：不承诺无谐音、不自称文化权威、不虚构付费能力、方言判不了就直说。
- 具体文化知识（nanori / dollimja / McCune-Reischauer / 字辈 / 声调）是这个站真正的护城河，不要为了"更简短"而删。
