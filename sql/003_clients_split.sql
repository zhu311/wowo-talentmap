-- 迁移：区分「客户」与「公司档案」
--
-- 背景：companies 表同时承担候选人任职单位与签约客户两个角色，
-- 简历解析会自动建公司，导致客户列表里混进候选人老东家。
-- 加 is_client 显式区分：只有猎头主动录入/转化的才是客户。
--
-- 存量数据一律保持 false，不自动提升任何公司为客户。
-- 幂等，可重复执行。

ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS is_client boolean DEFAULT false NOT NULL;

COMMENT ON COLUMN public.companies.is_client IS
    '是否为签约客户。false=仅为公司档案（候选人任职单位），true=猎头主动录入的客户。客户列表与项目下拉只看 true';

-- 索引：客户列表与项目下拉按 is_client 过滤
CREATE INDEX IF NOT EXISTS idx_companies_is_client
    ON public.companies (is_client) WHERE is_client = true;

-- 存量公司全部是 AI 解析自动建档，明确保持 false
UPDATE public.companies SET is_client = false WHERE is_client IS NULL;
