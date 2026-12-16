-- 迁移：市场细分赛道（第三级）
--
-- 为什么需要第三级：
--   industries 只有两级（一级「医疗/医药/器械」→ 二级「医疗器械」），
--   而「医疗器械」下面装着完全不相干的市场：
--     口腔种植体：士卓曼、卡瓦盛邦、奥齿泰、锦葵
--     生物样本库：万格、海尔生物、中科美菱、原能
--     医疗设备  ：美昕
--   只按二级判「同赛道」，会把种植体销售和样本库耗材销售连成同行，
--   顾问拿着这种关系去打电话，对方一句「我们不做这个」就露馅了。
--   行业分得越粗，关系越没用；宁可不连，也不要连错。
--
-- 关系判定的口径因此变成三级：
--   同 segment（细分赛道）        → 真同行，直接抢单，strength=strong
--   同 industry 但不同 segment    → 泛同行，可互通行业信息，strength=weak
--   一级相同但二级不同            → 不判关系
--
-- 幂等，可重复执行。

-- 主键/唯一/外键直接写在 CREATE TABLE 里（IF NOT EXISTS 已保证幂等）。
-- 不用 ALTER ... DROP CONSTRAINT + ADD 那套：companies.segment_id 的外键
-- 依赖 market_segments 的主键索引，先 DROP 主键会被依赖挡住，
-- 重跑迁移就报「multiple primary keys」。写在建表语句里没有这个顺序问题。
CREATE TABLE IF NOT EXISTS public.market_segments (
    id          integer NOT NULL PRIMARY KEY,
    industry_id integer NOT NULL REFERENCES public.industries(id) ON DELETE CASCADE,
    name        character varying(64) NOT NULL UNIQUE,
    note        text,
    is_active   boolean DEFAULT true NOT NULL,
    sort_order  integer DEFAULT 0 NOT NULL,
    created_at  timestamp with time zone DEFAULT now() NOT NULL,
    updated_at  timestamp with time zone DEFAULT now() NOT NULL
);

COMMENT ON TABLE public.market_segments IS
    '市场细分赛道（行业第三级）。用于判定「是否真的在同一个市场抢单」，'
    '二级行业太粗，同一二级下的公司常常互不相干。';
COMMENT ON COLUMN public.market_segments.industry_id IS
    '上级二级行业 id，指向 industries 中 level=2 的记录。';

CREATE INDEX IF NOT EXISTS idx_market_segments_industry
    ON public.market_segments (industry_id);

-- 公司挂到细分赛道。可空：不知道就空着，不要硬塞。
ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS segment_id integer;

-- 外键只补不删。用 DROP + ADD 重跑一次，中间会有一瞬 companies.segment_id
-- 没有外键约束，恰好这时有写入就会落进脏数据；而且 ADD 若因故失败，
-- 外键就彻底丢了。改成「不存在才建」，任何一次重跑都不会动已有约束。
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conname = 'companies_segment_id_fkey'
           AND conrelid = 'public.companies'::regclass
    ) THEN
        ALTER TABLE public.companies
            ADD CONSTRAINT companies_segment_id_fkey
            FOREIGN KEY (segment_id) REFERENCES public.market_segments(id) ON DELETE SET NULL;
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS idx_companies_segment
    ON public.companies (segment_id);

-- ------------------------------------------------------------
-- 初始细分赛道（只覆盖当前库里真有公司的赛道，不做无限扩张）
-- ------------------------------------------------------------
INSERT INTO public.market_segments (id, industry_id, name, note, sort_order)
VALUES
    (1, 48, '口腔种植体/牙科器械', '种植体、基台、牙科修复材料及配套设备', 10),
    (2, 48, '生物样本库/低温存储',  '样本库整体方案、冻存耗材、低温存储设备', 20),
    (3, 48, '实验室耗材/科研试剂',  '通用实验室耗材、试剂、移液耗材', 30),
    (4, 48, '医疗设备/监护影像',    '监护、影像、手术设备等临床设备', 40),
    (5, 47, '细胞存储与细胞治疗',   '干细胞/免疫细胞存储、细胞治疗', 50),
    (6, 47, '中药/中药材',          '中药材种植、饮片、中成药', 60),
    (7, 47, '化学药/仿制药',        '化学制剂、仿制药、原料药', 70),
    -- 原能做细胞存储，也造低温样本库设备，是万格的真对手。
    -- 它工商上归生物医药（47），但业务落在样本库赛道，所以单独开一条
    -- 挂在生物医药下，避免和「细胞治疗」混成一起。
    (8, 47, '细胞存储/样本库',      '细胞库、样本库建设与存储服务', 80)
ON CONFLICT (id) DO UPDATE
    SET industry_id = EXCLUDED.industry_id,
        name = EXCLUDED.name,
        note = EXCLUDED.note,
        sort_order = EXCLUDED.sort_order,
        updated_at = now();

-- ------------------------------------------------------------
-- 授权
-- ------------------------------------------------------------
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tm_app') THEN
        EXECUTE 'GRANT SELECT, INSERT, UPDATE, DELETE
                 ON public.market_segments TO tm_app';
    END IF;
END
$$;
