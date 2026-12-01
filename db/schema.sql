-- Namefolk 名字库 / name library
-- PostgreSQL 15+。设计目标：一次生成永久可查，95% 的请求只做「过滤 + 加权抽样」，不调用模型。
--
-- 三条约束决定了表结构：
-- 1) 一个名字必须能回答三件事：怎么写、怎么读、什么意思 —— 分别对应 script / roman / meaning。
-- 2) 中文姓氏、日文姓氏、精灵音节是三类不同的原子，但检索方式一样，所以共用一张表 + kind 区分。
-- 3) 组合名（王浩然）不能只存字符串，必须能指回它由哪个姓、哪个名字组成，否则改名库时无法重算。

CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- ---------------------------------------------------------------- 名字原子表

CREATE TABLE IF NOT EXISTS names (
    id              BIGSERIAL PRIMARY KEY,

    -- 文化域：zh 中文 / ja 日文 / elf 精灵
    culture         TEXT NOT NULL CHECK (culture IN ('zh', 'ja', 'elf')),

    -- 原子类型：surname 姓 / given 名 / full 组合全名 / syllable 精灵音节
    kind            TEXT NOT NULL CHECK (kind IN ('surname', 'given', 'full', 'syllable')),

    -- 书写形式：汉字、日文汉字、或拉丁音节（Ael / thil）
    script          TEXT NOT NULL,
    -- 归一化书写：去空格、转小写、全角转半角，用于唯一约束与检索
    script_norm     TEXT NOT NULL,

    -- 读法：拼音（带声调）或 romaji（Hepburn，不带长音符号）
    roman           TEXT,
    roman_norm      TEXT,          -- 去声调、去空格、小写，用户输入 "li yuxuan" 也能命中
    initial         CHAR(1),       -- 首字母，供 A–Z 筛选

    -- 性别倾向：any 中性 / female / male
    gender          TEXT NOT NULL DEFAULT 'any' CHECK (gender IN ('any', 'female', 'male')),

    -- 含义：解释汉字或音节的字面意思，不做族源考证
    meaning         TEXT,

    -- 音节数：中文 2–3（姓 1 + 名 2），日文 2–5，精灵 2
    syllables       SMALLINT,

    -- 稀有度：common 常用 / mid 中等 / rare 生僻
    rarity          TEXT NOT NULL DEFAULT 'common' CHECK (rarity IN ('common', 'mid', 'rare')),

    -- 风格域：中文用年代（classic / modern / literary），日文留空，精灵用 high / wood / dark / sea
    style           TEXT,

    -- 频次排名：仅对中文、日文大姓有值，其余为 NULL
    rank            INTEGER,

    -- 语义标签：moon / jewel / virtue / nature，供「含义标签」筛选
    tags            TEXT[] NOT NULL DEFAULT '{}',

    -- 抽样权重：常用 4 / 中等 2 / 生僻 1。与 rarity 分开存，便于以后按数据调权重
    weight          SMALLINT NOT NULL DEFAULT 4,

    -- 数据来源：seed 人工种子 / combinatorial 组合派生 / ai 模型兜底后写回
    source          TEXT NOT NULL DEFAULT 'seed'
                    CHECK (source IN ('seed', 'combinatorial', 'ai')),
    confidence      NUMERIC(3, 2) NOT NULL DEFAULT 1.00,   -- 0–1，ai 生成的行低于 1

    -- 组合名的构成：只有 kind = 'full' 时才有值
    parent_surname  BIGINT REFERENCES names (id) ON DELETE SET NULL,
    parent_given    BIGINT REFERENCES names (id) ON DELETE SET NULL,

    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 同一个「书写 + 读法」在一个文化域内只能有一条，避免组合派生时重复插入
CREATE UNIQUE INDEX IF NOT EXISTS names_unique_script_roman
    ON names (culture, kind, script_norm, COALESCE(roman_norm, ''));

-- 主查询路径：按文化域 + 类型 + 性别取候选池
CREATE INDEX IF NOT EXISTS names_pool_idx
    ON names (culture, kind, gender, rarity) WHERE is_active;

-- 首字母筛选
CREATE INDEX IF NOT EXISTS names_initial_idx
    ON names (culture, initial) WHERE is_active;

-- 含义标签筛选（数组包含查询）
CREATE INDEX IF NOT EXISTS names_tags_gin ON names USING gin (tags);

-- 「意为月亮的名字」这类模糊检索
CREATE INDEX IF NOT EXISTS names_meaning_trgm
    ON names USING gin (meaning gin_trgm_ops);
CREATE INDEX IF NOT EXISTS names_roman_trgm
    ON names USING gin (roman_norm gin_trgm_ops);

COMMENT ON TABLE names IS '名字原子库：姓、名、组合全名、精灵音节共用一张表，靠 culture + kind 区分';
COMMENT ON COLUMN names.weight IS '加权抽样的权重；rarity 是标签，weight 是实际概率，两者可独立调整';
COMMENT ON COLUMN names.parent_given IS '组合全名的构成之一；改名字库后可据此重算所有派生全名';

-- ---------------------------------------------------------------- AI 兜底层

-- 只用三处：用户自定义需求、新名字首次解读、英文名一对一定制。
-- 命中即写回，第二次同样请求直接读缓存，成本归零。
CREATE TABLE IF NOT EXISTS ai_interpretations (
    id              BIGSERIAL PRIMARY KEY,
    request_hash    TEXT NOT NULL UNIQUE,       -- 归一化后的请求指纹（如 sha256(需求文本 + 性别 + 语言)）
    request_text    TEXT NOT NULL,              -- 原始用户需求
    result          JSONB NOT NULL,             -- 结构化结果：名字数组 + 含义 + 读音 + 标签
    -- 结果是否已回写 names 表成为正式条目；true 表示以后不花钱
    promoted        BOOLEAN NOT NULL DEFAULT FALSE,
    model           TEXT,
    tokens_in       INTEGER,
    tokens_out      INTEGER,
    cost_usd        NUMERIC(10, 6),
    hit_count       INTEGER NOT NULL DEFAULT 0, -- 被复用次数
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS ai_cache_promoted_idx ON ai_interpretations (promoted, created_at);

COMMENT ON TABLE ai_interpretations IS 'AI 兜底缓存：promoted = true 的行已回写 names，等同永久免费';

-- ---------------------------------------------------------------- 额度与付费

-- 匿名 3 次/天、登录 10 次/天的限额记在这里。
-- subject 存匿名指纹（IP + UA 的加盐哈希）或用户 ID，不存原始 IP。
CREATE TABLE IF NOT EXISTS usage_quotas (
    subject         TEXT NOT NULL,
    day             DATE NOT NULL,
    ai_calls        INTEGER NOT NULL DEFAULT 0,
    batch_exports   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (subject, day)
);

-- 一次性付费解锁：$3.99–4.99 买「批量生成 100 个 + CSV/PDF 导出 + 去广告」。
-- 不订阅，所以没有续费字段，只有一次性订单。
CREATE TABLE IF NOT EXISTS entitlements (
    id              BIGSERIAL PRIMARY KEY,
    subject         TEXT NOT NULL,
    sku             TEXT NOT NULL DEFAULT 'batch_export',   -- 免费层之外唯一在卖的东西
    order_ref       TEXT,
    purchased_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (subject, sku)
);

-- ---------------------------------------------------------------- SEO 目标词台账

-- 前 8 页的目标词与难度都记在这里，上线后按周回填实际排名。
-- 这张表是「别把首页瞄准 name generator 这种难度 91.7 的词」这条纪律的落地位置。
CREATE TABLE IF NOT EXISTS page_targets (
    id              BIGSERIAL PRIMARY KEY,
    url             TEXT NOT NULL UNIQUE,           -- 如 /chinese-last-names/
    target_keyword  TEXT NOT NULL,                  -- 一页一词，不许并列
    search_volume   INTEGER,                        -- 美国口径月搜索量
    kd              NUMERIC(4, 1),                  -- 0–100 难度
    cpc_low         NUMERIC(6, 2),
    cpc_high        NUMERIC(6, 2),
    holder          TEXT,                           -- 当前占位者（域名 + DR）
    batch           SMALLINT NOT NULL DEFAULT 1,     -- 第几批上线：1 / 2 / 3
    status          TEXT NOT NULL DEFAULT 'planned'
                    CHECK (status IN ('planned', 'draft', 'live', 'ranking', 'dropped')),
    live_on         DATE,
    rank_now        SMALLINT,
    notes           TEXT
);

COMMENT ON TABLE page_targets IS '每页一个目标词；同名异写（chinese names / chinese name）必须合并到一行';

-- ---------------------------------------------------------------- 抽样函数

-- 条件查询：性别 + 首字母 + 稀有度 + 含义标签 → 加权抽样 N 条。
-- 这是 95% 请求走的那条路径，不产生任何模型费用。
CREATE OR REPLACE FUNCTION pick_names(
    p_culture   TEXT,
    p_kind      TEXT,
    p_gender    TEXT DEFAULT 'any',
    p_initial   CHAR(1) DEFAULT NULL,
    p_rarity    TEXT DEFAULT NULL,
    p_tags      TEXT[] DEFAULT NULL,
    p_limit     INTEGER DEFAULT 10
) RETURNS TABLE (
    id BIGINT, script TEXT, roman TEXT, meaning TEXT, rarity TEXT, tags TEXT[]
) AS $$
BEGIN
    RETURN QUERY
    SELECT n.id, n.script, n.roman, n.meaning, n.rarity, n.tags
    FROM names n
    WHERE n.is_active
      AND n.culture = p_culture
      AND n.kind = p_kind
      AND (p_gender IS NULL OR p_gender = 'any' OR n.gender IN (p_gender, 'any'))
      AND (p_initial IS NULL OR n.initial = p_initial)
      AND (p_rarity IS NULL OR n.rarity = p_rarity)
      AND (p_tags IS NULL OR n.tags && p_tags)
    ORDER BY -ln(1 - random()) / n.weight   -- 按权重做无重复加权抽样，不是简单的 ORDER BY random()
    LIMIT p_limit;
END;
$$ LANGUAGE plpgsql STABLE;

COMMENT ON FUNCTION pick_names IS '加权随机抽样：weight 越大越常出现，且不会先算全表再随机';

-- ---------------------------------------------------------------- updated_at

CREATE OR REPLACE FUNCTION touch_updated_at() RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS names_touch ON names;
CREATE TRIGGER names_touch
    BEFORE UPDATE ON names
    FOR EACH ROW EXECUTE FUNCTION touch_updated_at();
