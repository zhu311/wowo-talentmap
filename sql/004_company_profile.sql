-- 迁移：公司深度档案 + 竞争对手关联
--
-- 背景：companies 表原本只放「名称/行业/规模/营收/股票代码/官网/备注」几个字段，
-- 猎头真正需要的是「这家公司是什么来头、靠什么赚钱、谁在跟它抢单」，
-- 这些内容放不进 note，也不该塞进 note（note 会被 AI 解析履历时覆盖）。
--
-- 两张表：
--   company_profiles     一家公司一行，按六段式结构存档案正文
--   company_competitors  竞争对手关联（双向可查，竞争对手本身也是 companies 里的公司档案）
--
-- 幂等，可重复执行。

-- ------------------------------------------------------------
-- 公司深度档案
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.company_profiles (
    company_id integer NOT NULL,

    -- 一、基础信息
    former_name         text,   -- 曾用名
    founded_date        text,   -- 成立时间
    legal_person        text,   -- 法定代表人
    registered_capital  text,   -- 注册资本
    reg_address         text,   -- 注册地址
    company_status      text,   -- 企业状态（存续/注销…）

    -- 二、行业定位
    industry_detail     text,   -- 所属行业（细分口径，比 companies.industry 更细）
    positioning         text,   -- 核心定位
    business_model      text,   -- 业务模式

    -- 三、公司规模与实力
    headcount_note      text,   -- 人员规模（工商口径与招聘平台口径常打架，都写上）
    revenue_note        text,   -- 营收规模
    qualifications      text,   -- 资质荣誉
    ip_assets           text,   -- 知识产权

    -- 四、主营业务与产品
    products_hardware   text,   -- 硬件与耗材
    products_software   text,   -- 软件系统
    services            text,   -- 专业服务

    -- 五、股权与集团背景
    group_background    text,   -- 集团背景
    shareholders        text,   -- 主要股东

    -- 六、行业地位与客户基础
    market_position     text,   -- 行业地位
    client_base         text,   -- 客户基础

    -- 竞争分析：一条一行，要求短句，不写段落
    strengths           text,
    weaknesses          text,

    -- 溯源：这份档案是人工写的还是模型生成的
    source              character varying(16) DEFAULT 'manual' NOT NULL,
    confidence          character varying(16),
    confidence_note     text,
    model               character varying(64),
    generated_at        timestamp with time zone,

    updated_by          integer,
    created_at          timestamp with time zone DEFAULT now() NOT NULL,
    updated_at          timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE public.company_profiles IS
    '公司深度档案，一家公司一行。companies 只放检索用的短字段，这里放正文。';
COMMENT ON COLUMN public.company_profiles.source IS
    'manual=人工录入 / ai=模型生成未改 / ai_edited=模型生成后人工修订';
COMMENT ON COLUMN public.company_profiles.strengths IS
    '核心优势，一条一行。要求短句直接，不要段落。';
COMMENT ON COLUMN public.company_profiles.weaknesses IS
    '核心劣势，一条一行。要求短句直接，不要段落。';

ALTER TABLE ONLY public.company_profiles DROP CONSTRAINT IF EXISTS company_profiles_pkey;
ALTER TABLE ONLY public.company_profiles
    ADD CONSTRAINT company_profiles_pkey PRIMARY KEY (company_id);

ALTER TABLE ONLY public.company_profiles DROP CONSTRAINT IF EXISTS company_profiles_company_id_fkey;
ALTER TABLE ONLY public.company_profiles
    ADD CONSTRAINT company_profiles_company_id_fkey
    FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.company_profiles DROP CONSTRAINT IF EXISTS company_profiles_updated_by_fkey;
ALTER TABLE ONLY public.company_profiles
    ADD CONSTRAINT company_profiles_updated_by_fkey
    FOREIGN KEY (updated_by) REFERENCES public.users(id) ON DELETE SET NULL;

-- ------------------------------------------------------------
-- 竞争对手关联
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.company_competitors (
    company_id    integer NOT NULL,
    competitor_id integer NOT NULL,
    note          text,     -- 一句话说明「在哪块抢单」
    created_at    timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE public.company_competitors IS
    '竞争对手关联。competitor_id 指向 companies 里真实存在的公司档案，'
    '所以竞争对手自己也会有档案，可以继续往下挖。';

ALTER TABLE ONLY public.company_competitors DROP CONSTRAINT IF EXISTS company_competitors_pkey;
ALTER TABLE ONLY public.company_competitors
    ADD CONSTRAINT company_competitors_pkey PRIMARY KEY (company_id, competitor_id);

ALTER TABLE ONLY public.company_competitors DROP CONSTRAINT IF EXISTS company_competitors_company_id_fkey;
ALTER TABLE ONLY public.company_competitors
    ADD CONSTRAINT company_competitors_company_id_fkey
    FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.company_competitors DROP CONSTRAINT IF EXISTS company_competitors_competitor_id_fkey;
ALTER TABLE ONLY public.company_competitors
    ADD CONSTRAINT company_competitors_competitor_id_fkey
    FOREIGN KEY (competitor_id) REFERENCES public.companies(id) ON DELETE CASCADE;

-- 自己不能是自己的竞争对手
ALTER TABLE ONLY public.company_competitors DROP CONSTRAINT IF EXISTS company_competitors_no_self;
ALTER TABLE ONLY public.company_competitors
    ADD CONSTRAINT company_competitors_no_self CHECK (company_id <> competitor_id);

CREATE INDEX IF NOT EXISTS idx_company_competitors_competitor
    ON public.company_competitors (competitor_id);

-- ------------------------------------------------------------
-- 授权
-- ------------------------------------------------------------
-- 迁移通常用 postgres 超级用户跑，表就落在 postgres 名下；
-- 而应用连库用的是 tm_app。PostgreSQL 里「属主之外无权限」，
-- 不给授权的话页面一查就是 permission denied → 500。
-- 这里显式授给应用账号；换过应用账号的话把 tm_app 改成实际账号。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tm_app') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE
                 ON public.company_profiles TO tm_app';
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE
                 ON public.company_competitors TO tm_app';
    END IF;
END
$$;
