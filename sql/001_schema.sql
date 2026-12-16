--
-- PostgreSQL database dump
--



-- Dumped from database version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

ALTER TABLE IF EXISTS ONLY public.users DROP CONSTRAINT IF EXISTS users_team_id_fkey;
ALTER TABLE IF EXISTS ONLY public.users DROP CONSTRAINT IF EXISTS users_role_id_fkey;
ALTER TABLE IF EXISTS ONLY public.teams DROP CONSTRAINT IF EXISTS teams_leader_fk;
ALTER TABLE IF EXISTS ONLY public.tasks DROP CONSTRAINT IF EXISTS tasks_project_id_fkey;
ALTER TABLE IF EXISTS ONLY public.tasks DROP CONSTRAINT IF EXISTS tasks_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.tasks DROP CONSTRAINT IF EXISTS tasks_created_by_fkey;
ALTER TABLE IF EXISTS ONLY public.tasks DROP CONSTRAINT IF EXISTS tasks_assignee_id_fkey;
ALTER TABLE IF EXISTS ONLY public.stage_logs DROP CONSTRAINT IF EXISTS stage_logs_pc_id_fkey;
ALTER TABLE IF EXISTS ONLY public.stage_logs DROP CONSTRAINT IF EXISTS stage_logs_operator_id_fkey;
ALTER TABLE IF EXISTS ONLY public.sources DROP CONSTRAINT IF EXISTS sources_created_by_fkey;
ALTER TABLE IF EXISTS ONLY public.sessions DROP CONSTRAINT IF EXISTS sessions_user_id_fkey;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_owner_id_fkey;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_contract_id_fkey;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_client_contact_id_fkey;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_client_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.project_members DROP CONSTRAINT IF EXISTS project_members_user_id_fkey;
ALTER TABLE IF EXISTS ONLY public.project_members DROP CONSTRAINT IF EXISTS project_members_project_id_fkey;
ALTER TABLE IF EXISTS ONLY public.project_candidates DROP CONSTRAINT IF EXISTS project_candidates_project_id_fkey;
ALTER TABLE IF EXISTS ONLY public.project_candidates DROP CONSTRAINT IF EXISTS project_candidates_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.project_candidates DROP CONSTRAINT IF EXISTS project_candidates_added_by_fkey;
ALTER TABLE IF EXISTS ONLY public.persons DROP CONSTRAINT IF EXISTS persons_owner_id_fkey;
ALTER TABLE IF EXISTS ONLY public.persons DROP CONSTRAINT IF EXISTS persons_merged_into_fkey;
ALTER TABLE IF EXISTS ONLY public.persons DROP CONSTRAINT IF EXISTS persons_current_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_skills DROP CONSTRAINT IF EXISTS person_skills_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_locks DROP CONSTRAINT IF EXISTS person_locks_project_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_locks DROP CONSTRAINT IF EXISTS person_locks_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_locks DROP CONSTRAINT IF EXISTS person_locks_locked_by_fkey;
ALTER TABLE IF EXISTS ONLY public.person_experiences DROP CONSTRAINT IF EXISTS person_experiences_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_experiences DROP CONSTRAINT IF EXISTS person_experiences_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_events DROP CONSTRAINT IF EXISTS person_events_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_events DROP CONSTRAINT IF EXISTS person_events_created_by_fkey;
ALTER TABLE IF EXISTS ONLY public.person_contacts DROP CONSTRAINT IF EXISTS person_contacts_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_client_accounts DROP CONSTRAINT IF EXISTS person_client_accounts_source_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_client_accounts DROP CONSTRAINT IF EXISTS person_client_accounts_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_client_accounts DROP CONSTRAINT IF EXISTS person_client_accounts_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_channels DROP CONSTRAINT IF EXISTS person_channels_source_id_fkey;
ALTER TABLE IF EXISTS ONLY public.person_channels DROP CONSTRAINT IF EXISTS person_channels_person_id_fkey;
ALTER TABLE IF EXISTS ONLY public.org_units DROP CONSTRAINT IF EXISTS org_units_parent_id_fkey;
ALTER TABLE IF EXISTS ONLY public.org_units DROP CONSTRAINT IF EXISTS org_units_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.match_runs DROP CONSTRAINT IF EXISTS match_runs_created_by_fkey;
ALTER TABLE IF EXISTS ONLY public.match_notes DROP CONSTRAINT IF EXISTS match_notes_created_by_fkey;
ALTER TABLE IF EXISTS ONLY public.industries DROP CONSTRAINT IF EXISTS industries_parent_id_fkey;
ALTER TABLE IF EXISTS ONLY public.field_provenance DROP CONSTRAINT IF EXISTS field_provenance_source_id_fkey;
ALTER TABLE IF EXISTS ONLY public.field_provenance DROP CONSTRAINT IF EXISTS field_provenance_collected_by_fkey;
ALTER TABLE IF EXISTS ONLY public.exports DROP CONSTRAINT IF EXISTS exports_requester_id_fkey;
ALTER TABLE IF EXISTS ONLY public.exports DROP CONSTRAINT IF EXISTS exports_project_id_fkey;
ALTER TABLE IF EXISTS ONLY public.exports DROP CONSTRAINT IF EXISTS exports_approver_id_fkey;
ALTER TABLE IF EXISTS ONLY public.dict_items DROP CONSTRAINT IF EXISTS dict_items_parent_id_fkey;
ALTER TABLE IF EXISTS ONLY public.dict_items DROP CONSTRAINT IF EXISTS dict_items_dtype_fkey;
ALTER TABLE IF EXISTS ONLY public.companies DROP CONSTRAINT IF EXISTS companies_parent_id_fkey;
ALTER TABLE IF EXISTS ONLY public.companies DROP CONSTRAINT IF EXISTS companies_industry_id_fkey;
ALTER TABLE IF EXISTS ONLY public.client_contracts DROP CONSTRAINT IF EXISTS client_contracts_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.client_contacts DROP CONSTRAINT IF EXISTS client_contacts_company_id_fkey;
ALTER TABLE IF EXISTS ONLY public.audit_logs DROP CONSTRAINT IF EXISTS audit_logs_user_id_fkey;
ALTER TABLE IF EXISTS ONLY public.attachments DROP CONSTRAINT IF EXISTS attachments_uploaded_by_fkey;
DROP TRIGGER IF EXISTS trg_enforce_stage_log ON public.project_candidates;
DROP TRIGGER IF EXISTS trg_audit_no_update ON public.audit_logs;
DROP TRIGGER IF EXISTS trg_audit_no_delete ON public.audit_logs;
DROP INDEX IF EXISTS public.uq_attach_sha;
DROP INDEX IF EXISTS public.idx_tasks_assignee;
DROP INDEX IF EXISTS public.idx_stagelog_pc;
DROP INDEX IF EXISTS public.idx_sessions_user;
DROP INDEX IF EXISTS public.idx_prov_entity;
DROP INDEX IF EXISTS public.idx_projects_status;
DROP INDEX IF EXISTS public.idx_projects_owner;
DROP INDEX IF EXISTS public.idx_projects_client;
DROP INDEX IF EXISTS public.idx_persons_status;
DROP INDEX IF EXISTS public.idx_persons_salary;
DROP INDEX IF EXISTS public.idx_persons_owner;
DROP INDEX IF EXISTS public.idx_persons_name;
DROP INDEX IF EXISTS public.idx_persons_exp;
DROP INDEX IF EXISTS public.idx_persons_edu;
DROP INDEX IF EXISTS public.idx_persons_company;
DROP INDEX IF EXISTS public.idx_persons_city;
DROP INDEX IF EXISTS public.idx_pch_person;
DROP INDEX IF EXISTS public.idx_pca_person;
DROP INDEX IF EXISTS public.idx_pc_project_stage;
DROP INDEX IF EXISTS public.idx_pc_person;
DROP INDEX IF EXISTS public.idx_org_company;
DROP INDEX IF EXISTS public.idx_mr_subject;
DROP INDEX IF EXISTS public.idx_mn_lookup;
DROP INDEX IF EXISTS public.idx_industries_parent;
DROP INDEX IF EXISTS public.idx_industries_active;
DROP INDEX IF EXISTS public.idx_exp_person;
DROP INDEX IF EXISTS public.idx_exp_company;
DROP INDEX IF EXISTS public.idx_events_person;
DROP INDEX IF EXISTS public.idx_dict_items_dtype;
DROP INDEX IF EXISTS public.idx_dict_items_active;
DROP INDEX IF EXISTS public.idx_contacts_person;
DROP INDEX IF EXISTS public.idx_contacts_hash;
DROP INDEX IF EXISTS public.idx_companies_parent;
DROP INDEX IF EXISTS public.idx_companies_industry_id;
DROP INDEX IF EXISTS public.idx_companies_industry;
DROP INDEX IF EXISTS public.idx_companies_is_client;
DROP INDEX IF EXISTS public.idx_cc_company;
DROP INDEX IF EXISTS public.idx_audit_user;
DROP INDEX IF EXISTS public.idx_audit_time;
DROP INDEX IF EXISTS public.idx_audit_action;
DROP INDEX IF EXISTS public.idx_attach_entity;
ALTER TABLE IF EXISTS ONLY public.users DROP CONSTRAINT IF EXISTS users_username_key;
ALTER TABLE IF EXISTS ONLY public.users DROP CONSTRAINT IF EXISTS users_pkey;
ALTER TABLE IF EXISTS ONLY public.teams DROP CONSTRAINT IF EXISTS teams_pkey;
ALTER TABLE IF EXISTS ONLY public.teams DROP CONSTRAINT IF EXISTS teams_name_key;
ALTER TABLE IF EXISTS ONLY public.tasks DROP CONSTRAINT IF EXISTS tasks_pkey;
ALTER TABLE IF EXISTS ONLY public.stage_logs DROP CONSTRAINT IF EXISTS stage_logs_pkey;
ALTER TABLE IF EXISTS ONLY public.sources DROP CONSTRAINT IF EXISTS sources_pkey;
ALTER TABLE IF EXISTS ONLY public.sessions DROP CONSTRAINT IF EXISTS sessions_token_hash_key;
ALTER TABLE IF EXISTS ONLY public.sessions DROP CONSTRAINT IF EXISTS sessions_pkey;
ALTER TABLE IF EXISTS ONLY public.roles DROP CONSTRAINT IF EXISTS roles_pkey;
ALTER TABLE IF EXISTS ONLY public.roles DROP CONSTRAINT IF EXISTS roles_code_key;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_pkey;
ALTER TABLE IF EXISTS ONLY public.projects DROP CONSTRAINT IF EXISTS projects_code_key;
ALTER TABLE IF EXISTS ONLY public.project_members DROP CONSTRAINT IF EXISTS project_members_pkey;
ALTER TABLE IF EXISTS ONLY public.project_candidates DROP CONSTRAINT IF EXISTS project_candidates_project_id_person_id_key;
ALTER TABLE IF EXISTS ONLY public.project_candidates DROP CONSTRAINT IF EXISTS project_candidates_pkey;
ALTER TABLE IF EXISTS ONLY public.persons DROP CONSTRAINT IF EXISTS persons_pkey;
ALTER TABLE IF EXISTS ONLY public.person_skills DROP CONSTRAINT IF EXISTS person_skills_pkey;
ALTER TABLE IF EXISTS ONLY public.person_locks DROP CONSTRAINT IF EXISTS person_locks_pkey;
ALTER TABLE IF EXISTS ONLY public.person_experiences DROP CONSTRAINT IF EXISTS person_experiences_pkey;
ALTER TABLE IF EXISTS ONLY public.person_events DROP CONSTRAINT IF EXISTS person_events_pkey;
ALTER TABLE IF EXISTS ONLY public.person_contacts DROP CONSTRAINT IF EXISTS person_contacts_pkey;
ALTER TABLE IF EXISTS ONLY public.person_client_accounts DROP CONSTRAINT IF EXISTS person_client_accounts_pkey;
ALTER TABLE IF EXISTS ONLY public.person_client_accounts DROP CONSTRAINT IF EXISTS person_client_accounts_person_id_name_key;
ALTER TABLE IF EXISTS ONLY public.person_channels DROP CONSTRAINT IF EXISTS person_channels_pkey;
ALTER TABLE IF EXISTS ONLY public.person_channels DROP CONSTRAINT IF EXISTS person_channels_person_id_province_key;
ALTER TABLE IF EXISTS ONLY public.org_units DROP CONSTRAINT IF EXISTS org_units_pkey;
ALTER TABLE IF EXISTS ONLY public.match_runs DROP CONSTRAINT IF EXISTS match_runs_pkey;
ALTER TABLE IF EXISTS ONLY public.match_notes DROP CONSTRAINT IF EXISTS match_notes_side_subject_id_target_id_key;
ALTER TABLE IF EXISTS ONLY public.match_notes DROP CONSTRAINT IF EXISTS match_notes_pkey;
ALTER TABLE IF EXISTS ONLY public.industries DROP CONSTRAINT IF EXISTS industries_pkey;
ALTER TABLE IF EXISTS ONLY public.industries DROP CONSTRAINT IF EXISTS industries_name_key;
ALTER TABLE IF EXISTS ONLY public.field_provenance DROP CONSTRAINT IF EXISTS field_provenance_pkey;
ALTER TABLE IF EXISTS ONLY public.exports DROP CONSTRAINT IF EXISTS exports_pkey;
ALTER TABLE IF EXISTS ONLY public.dict_types DROP CONSTRAINT IF EXISTS dict_types_pkey;
ALTER TABLE IF EXISTS ONLY public.dict_items DROP CONSTRAINT IF EXISTS dict_items_pkey;
ALTER TABLE IF EXISTS ONLY public.dict_items DROP CONSTRAINT IF EXISTS dict_items_dtype_name_parent_id_key;
ALTER TABLE IF EXISTS ONLY public.companies DROP CONSTRAINT IF EXISTS companies_pkey;
ALTER TABLE IF EXISTS ONLY public.companies DROP CONSTRAINT IF EXISTS companies_name_key;
ALTER TABLE IF EXISTS ONLY public.client_contracts DROP CONSTRAINT IF EXISTS client_contracts_pkey;
ALTER TABLE IF EXISTS ONLY public.client_contacts DROP CONSTRAINT IF EXISTS client_contacts_pkey;
ALTER TABLE IF EXISTS ONLY public.audit_logs DROP CONSTRAINT IF EXISTS audit_logs_pkey;
ALTER TABLE IF EXISTS ONLY public.attachments DROP CONSTRAINT IF EXISTS attachments_pkey;
ALTER TABLE IF EXISTS ONLY public.app_config DROP CONSTRAINT IF EXISTS app_config_pkey;
ALTER TABLE IF EXISTS public.users ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.teams ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.tasks ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.stage_logs ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.sources ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.sessions ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.roles ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.projects ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.project_candidates ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.persons ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.person_experiences ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.person_events ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.person_contacts ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.person_client_accounts ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.person_channels ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.org_units ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.match_runs ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.match_notes ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.industries ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.field_provenance ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.exports ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.dict_items ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.companies ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.client_contracts ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.client_contacts ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.audit_logs ALTER COLUMN id DROP DEFAULT;
ALTER TABLE IF EXISTS public.attachments ALTER COLUMN id DROP DEFAULT;
DROP SEQUENCE IF EXISTS public.users_id_seq;
DROP TABLE IF EXISTS public.users;
DROP SEQUENCE IF EXISTS public.teams_id_seq;
DROP TABLE IF EXISTS public.teams;
DROP SEQUENCE IF EXISTS public.tasks_id_seq;
DROP TABLE IF EXISTS public.tasks;
DROP SEQUENCE IF EXISTS public.stage_logs_id_seq;
DROP TABLE IF EXISTS public.stage_logs;
DROP SEQUENCE IF EXISTS public.sources_id_seq;
DROP TABLE IF EXISTS public.sources;
DROP SEQUENCE IF EXISTS public.sessions_id_seq;
DROP TABLE IF EXISTS public.sessions;
DROP SEQUENCE IF EXISTS public.roles_id_seq;
DROP TABLE IF EXISTS public.roles;
DROP SEQUENCE IF EXISTS public.projects_id_seq;
DROP TABLE IF EXISTS public.projects;
DROP TABLE IF EXISTS public.project_members;
DROP SEQUENCE IF EXISTS public.project_candidates_id_seq;
DROP TABLE IF EXISTS public.project_candidates;
DROP SEQUENCE IF EXISTS public.persons_id_seq;
DROP TABLE IF EXISTS public.persons;
DROP TABLE IF EXISTS public.person_skills;
DROP TABLE IF EXISTS public.person_locks;
DROP SEQUENCE IF EXISTS public.person_experiences_id_seq;
DROP TABLE IF EXISTS public.person_experiences;
DROP SEQUENCE IF EXISTS public.person_events_id_seq;
DROP TABLE IF EXISTS public.person_events;
DROP SEQUENCE IF EXISTS public.person_contacts_id_seq;
DROP TABLE IF EXISTS public.person_contacts;
DROP SEQUENCE IF EXISTS public.person_client_accounts_id_seq;
DROP TABLE IF EXISTS public.person_client_accounts;
DROP SEQUENCE IF EXISTS public.person_channels_id_seq;
DROP TABLE IF EXISTS public.person_channels;
DROP SEQUENCE IF EXISTS public.org_units_id_seq;
DROP TABLE IF EXISTS public.org_units;
DROP SEQUENCE IF EXISTS public.match_runs_id_seq;
DROP TABLE IF EXISTS public.match_runs;
DROP SEQUENCE IF EXISTS public.match_notes_id_seq;
DROP TABLE IF EXISTS public.match_notes;
DROP SEQUENCE IF EXISTS public.industries_id_seq;
DROP TABLE IF EXISTS public.industries;
DROP SEQUENCE IF EXISTS public.field_provenance_id_seq;
DROP TABLE IF EXISTS public.field_provenance;
DROP SEQUENCE IF EXISTS public.exports_id_seq;
DROP TABLE IF EXISTS public.exports;
DROP TABLE IF EXISTS public.dict_types;
DROP SEQUENCE IF EXISTS public.dict_items_id_seq;
DROP TABLE IF EXISTS public.dict_items;
-- 公司档案两张表必须在 companies 之前删：它们有外键指向 companies
DROP TABLE IF EXISTS public.company_competitors;
DROP TABLE IF EXISTS public.company_profiles;
DROP SEQUENCE IF EXISTS public.companies_id_seq;
DROP TABLE IF EXISTS public.companies;
DROP SEQUENCE IF EXISTS public.client_contracts_id_seq;
DROP TABLE IF EXISTS public.client_contracts;
DROP SEQUENCE IF EXISTS public.client_contacts_id_seq;
DROP TABLE IF EXISTS public.client_contacts;
DROP SEQUENCE IF EXISTS public.audit_logs_id_seq;
DROP TABLE IF EXISTS public.audit_logs;
DROP SEQUENCE IF EXISTS public.attachments_id_seq;
DROP TABLE IF EXISTS public.attachments;
DROP TABLE IF EXISTS public.app_config;
DROP FUNCTION IF EXISTS public.person_has_low_confidence(p_person_id integer, p_threshold numeric);
DROP FUNCTION IF EXISTS public.enforce_stage_log();
DROP FUNCTION IF EXISTS public.audit_immutable();
--
-- Name: audit_immutable(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.audit_immutable() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
BEGIN
    RAISE EXCEPTION '审计日志不可修改或删除（action=%，id=%）', TG_OP, COALESCE(OLD.id, 0);
END;
$$;


--
-- Name: enforce_stage_log(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.enforce_stage_log() RETURNS trigger
    LANGUAGE plpgsql
    AS $$
DECLARE
    n integer;
BEGIN
    IF NEW.stage IS DISTINCT FROM OLD.stage THEN
        -- 允许同一事务内已写入日志（函数先写日志再更新时 n>0）
        SELECT count(*) INTO n FROM stage_logs
        WHERE pc_id = NEW.id
          AND to_stage = NEW.stage
          AND created_at >= now() - interval '5 seconds';
        IF n = 0 THEN
            RAISE EXCEPTION
                '阶段变更必须留痕：请通过推进按钮操作（person_candidate id=%，% → %）',
                NEW.id, OLD.stage, NEW.stage;
        END IF;
        NEW.stage_updated_at := now();
    END IF;
    RETURN NEW;
END;
$$;


--
-- Name: person_has_low_confidence(integer, numeric); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.person_has_low_confidence(p_person_id integer, p_threshold numeric DEFAULT 0.5) RETURNS boolean
    LANGUAGE sql STABLE
    AS $$
    SELECT EXISTS (
        SELECT 1 FROM (
            SELECT DISTINCT ON (field_name) field_name, confidence, verify_status
            FROM field_provenance
            WHERE entity_type='person' AND entity_id=p_person_id
            ORDER BY field_name, collected_at DESC, id DESC
        ) latest
        WHERE latest.confidence < p_threshold
          AND latest.verify_status <> 'confirmed'
    );
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: app_config; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.app_config (
    key text NOT NULL,
    value text,
    is_secret boolean DEFAULT false NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_by integer
);


--
-- Name: attachments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.attachments (
    id bigint NOT NULL,
    entity_type character varying(16) NOT NULL,
    entity_id integer NOT NULL,
    file_name character varying(255) NOT NULL,
    stored_path character varying(512) NOT NULL,
    mime_type character varying(128),
    file_size bigint,
    sha256 character(64) NOT NULL,
    doc_kind character varying(24) DEFAULT 'resume'::character varying NOT NULL,
    parsed_at timestamp with time zone,
    parse_version character varying(16),
    uploaded_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT attachments_doc_kind_check CHECK (((doc_kind)::text = ANY ((ARRAY['resume'::character varying, 'certificate'::character varying, 'jd'::character varying, 'contract'::character varying, 'other'::character varying])::text[]))),
    CONSTRAINT attachments_entity_type_check CHECK (((entity_type)::text = ANY ((ARRAY['person'::character varying, 'project'::character varying, 'company'::character varying])::text[])))
);


--
-- Name: attachments_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.attachments_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: attachments_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.attachments_id_seq OWNED BY public.attachments.id;


--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id bigint NOT NULL,
    user_id integer,
    username character varying(64),
    action character varying(64) NOT NULL,
    entity_type character varying(24),
    entity_id integer,
    ip_address character varying(64),
    user_agent text,
    detail jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: audit_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.audit_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: audit_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.audit_logs_id_seq OWNED BY public.audit_logs.id;


--
-- Name: client_contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.client_contacts (
    id integer NOT NULL,
    company_id integer NOT NULL,
    name character varying(64) NOT NULL,
    title character varying(128),
    dept character varying(128),
    phone_enc text,
    email_enc text,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: client_contacts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.client_contacts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: client_contacts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.client_contacts_id_seq OWNED BY public.client_contacts.id;


--
-- Name: client_contracts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.client_contracts (
    id integer NOT NULL,
    company_id integer NOT NULL,
    code character varying(64),
    title character varying(255) NOT NULL,
    fee_rate character varying(32),
    signed_at date,
    expires_at date,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: client_contracts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.client_contracts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: client_contracts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.client_contracts_id_seq OWNED BY public.client_contracts.id;


--
-- Name: companies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.companies (
    id integer NOT NULL,
    name character varying(255) NOT NULL,
    short_name character varying(64),
    parent_id integer,
    stock_code character varying(32),
    industry character varying(64),
    scale character varying(32),
    revenue character varying(64),
    website character varying(255),
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    industry_id integer,
    is_client boolean DEFAULT false NOT NULL
);


--
-- Name: COLUMN companies.is_client; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.companies.is_client IS '是否为签约客户。false=仅为公司档案（候选人任职单位），true=猎头主动录入的客户。客户列表与项目下拉只看 true';


--
-- Name: COLUMN companies.industry_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.companies.industry_id IS '行业字典外键；industry 文本字段同步冗余，保证既有查询不改';


--
-- Name: companies_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.companies_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: companies_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.companies_id_seq OWNED BY public.companies.id;


--
-- Name: dict_items; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.dict_items (
    id integer NOT NULL,
    dtype character varying(32) NOT NULL,
    name character varying(128) NOT NULL,
    parent_id integer,
    code character varying(32),
    level integer DEFAULT 1 NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE dict_items; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.dict_items IS '字典条目：dtype 区分字典类别，parent_id 支持两级分类';


--
-- Name: dict_items_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.dict_items_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: dict_items_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.dict_items_id_seq OWNED BY public.dict_items.id;


--
-- Name: dict_types; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.dict_types (
    code character varying(32) NOT NULL,
    name character varying(64) NOT NULL,
    description text,
    has_parent boolean DEFAULT true NOT NULL,
    is_system boolean DEFAULT false NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE dict_types; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.dict_types IS '字典类型注册表：新增一类字典只需加一行，前端自动出现新标签页';


--
-- Name: exports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.exports (
    id bigint NOT NULL,
    requester_id integer NOT NULL,
    export_type character varying(32) NOT NULL,
    target_id integer,
    project_id integer,
    filters jsonb,
    reason text NOT NULL,
    status character varying(16) DEFAULT 'approved'::character varying NOT NULL,
    approver_id integer,
    approved_at timestamp with time zone,
    token character(64),
    expires_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT exports_status_check CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'approved'::character varying, 'rejected'::character varying, 'expired'::character varying])::text[])))
);


--
-- Name: exports_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.exports_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: exports_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.exports_id_seq OWNED BY public.exports.id;


--
-- Name: field_provenance; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.field_provenance (
    id bigint NOT NULL,
    entity_type character varying(16) NOT NULL,
    entity_id integer NOT NULL,
    field_name character varying(64) NOT NULL,
    source_id integer NOT NULL,
    collected_by integer,
    collected_at timestamp with time zone DEFAULT now() NOT NULL,
    confidence numeric(3,2) DEFAULT 0.50 NOT NULL,
    verify_status character varying(16) DEFAULT 'unverified'::character varying NOT NULL,
    valid_until timestamp with time zone,
    note text,
    CONSTRAINT field_provenance_confidence_check CHECK (((confidence >= (0)::numeric) AND (confidence <= (1)::numeric))),
    CONSTRAINT field_provenance_entity_type_check CHECK (((entity_type)::text = ANY ((ARRAY['person'::character varying, 'company'::character varying, 'org_unit'::character varying, 'project'::character varying])::text[]))),
    CONSTRAINT field_provenance_verify_status_check CHECK (((verify_status)::text = ANY ((ARRAY['unverified'::character varying, 'model_extracted'::character varying, 'confirmed'::character varying, 'disputed'::character varying, 'expired'::character varying])::text[])))
);


--
-- Name: field_provenance_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.field_provenance_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: field_provenance_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.field_provenance_id_seq OWNED BY public.field_provenance.id;


--
-- Name: industries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.industries (
    id integer NOT NULL,
    name character varying(64) NOT NULL,
    parent_id integer,
    code character varying(32),
    level integer DEFAULT 1 NOT NULL,
    sort_order integer DEFAULT 0 NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: TABLE industries; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.industries IS '行业字典：客户/项目行业取值的唯一来源，可在设置里维护';


--
-- Name: COLUMN industries.parent_id; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.industries.parent_id IS '上级行业，用于两级分类（大类/细分）';


--
-- Name: COLUMN industries.is_active; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.industries.is_active IS '停用后不再出现在新建选项里，但历史数据仍保留';


--
-- Name: industries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.industries_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: industries_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.industries_id_seq OWNED BY public.industries.id;


--
-- Name: match_notes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.match_notes (
    id integer NOT NULL,
    side character varying(16) NOT NULL,
    subject_id integer NOT NULL,
    target_id integer NOT NULL,
    reason text,
    risks text,
    action text,
    confidence character varying(16),
    model character varying(64),
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL
);


--
-- Name: match_notes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.match_notes_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: match_notes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.match_notes_id_seq OWNED BY public.match_notes.id;


--
-- Name: match_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.match_runs (
    id integer NOT NULL,
    side character varying(16) NOT NULL,
    subject_id integer NOT NULL,
    engine character varying(16) NOT NULL,
    n_candidate integer DEFAULT 0 NOT NULL,
    n_result integer DEFAULT 0 NOT NULL,
    model character varying(64),
    usage_json jsonb,
    note text,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL
);


--
-- Name: match_runs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.match_runs_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: match_runs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.match_runs_id_seq OWNED BY public.match_runs.id;


--
-- Name: org_units; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.org_units (
    id integer NOT NULL,
    company_id integer NOT NULL,
    name character varying(128) NOT NULL,
    parent_id integer,
    parent_uncertain boolean DEFAULT false NOT NULL,
    function_tags text[],
    level integer,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: org_units_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.org_units_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: org_units_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.org_units_id_seq OWNED BY public.org_units.id;


--
-- Name: person_channels; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_channels (
    id bigint NOT NULL,
    person_id integer NOT NULL,
    province character varying(32) NOT NULL,
    status character varying(32),
    agents_count integer,
    source_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: person_channels_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.person_channels_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: person_channels_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.person_channels_id_seq OWNED BY public.person_channels.id;


--
-- Name: person_client_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_client_accounts (
    id bigint NOT NULL,
    person_id integer NOT NULL,
    name character varying(255) NOT NULL,
    atype character varying(32),
    note text,
    company_id integer,
    source_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: person_client_accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.person_client_accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: person_client_accounts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.person_client_accounts_id_seq OWNED BY public.person_client_accounts.id;


--
-- Name: person_contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_contacts (
    id integer NOT NULL,
    person_id integer NOT NULL,
    ctype character varying(16) NOT NULL,
    value_enc text NOT NULL,
    value_hash character(64) NOT NULL,
    is_primary boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT person_contacts_ctype_check CHECK (((ctype)::text = ANY ((ARRAY['phone'::character varying, 'email'::character varying, 'wechat'::character varying, 'other'::character varying])::text[])))
);


--
-- Name: person_contacts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.person_contacts_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: person_contacts_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.person_contacts_id_seq OWNED BY public.person_contacts.id;


--
-- Name: person_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_events (
    id bigint NOT NULL,
    person_id integer NOT NULL,
    etype character varying(16) NOT NULL,
    content text NOT NULL,
    quick_tag character varying(32),
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT person_events_etype_check CHECK (((etype)::text = ANY ((ARRAY['note'::character varying, 'call'::character varying, 'email'::character varying, 'meeting'::character varying, 'quick'::character varying])::text[])))
);


--
-- Name: person_events_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.person_events_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: person_events_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.person_events_id_seq OWNED BY public.person_events.id;


--
-- Name: person_experiences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_experiences (
    id integer NOT NULL,
    person_id integer NOT NULL,
    company_id integer,
    company_name character varying(255) NOT NULL,
    title character varying(128),
    dept character varying(128),
    start_ym character varying(7),
    end_ym character varying(7),
    is_current boolean DEFAULT false NOT NULL,
    reports_to character varying(64),
    team_size integer,
    description text,
    sort_order integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: person_experiences_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.person_experiences_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: person_experiences_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.person_experiences_id_seq OWNED BY public.person_experiences.id;


--
-- Name: person_locks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_locks (
    person_id integer NOT NULL,
    locked_by integer NOT NULL,
    project_id integer,
    reason text,
    locked_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone
);


--
-- Name: person_skills; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.person_skills (
    person_id integer NOT NULL,
    skill character varying(64) NOT NULL
);


--
-- Name: persons; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.persons (
    id integer NOT NULL,
    name character varying(64) NOT NULL,
    gender character varying(8),
    birth_date date,
    city character varying(64),
    education_level character varying(16),
    school character varying(128),
    major character varying(128),
    years_exp numeric(4,1),
    current_company_id integer,
    current_title character varying(128),
    current_level character varying(32),
    current_dept character varying(128),
    reports_to_name character varying(64),
    team_size integer,
    salary_current numeric(10,0),
    salary_current_type character varying(8),
    salary_expected numeric(10,0),
    salary_expected_note text,
    job_status character varying(32),
    intent text,
    owner_id integer,
    source_channel character varying(64),
    is_quarantined boolean DEFAULT false NOT NULL,
    quarantine_reason text,
    merged_into integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT persons_salary_current_type_check CHECK (((salary_current_type)::text = ANY ((ARRAY['pre'::character varying, 'post'::character varying])::text[])))
);


--
-- Name: persons_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.persons_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: persons_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.persons_id_seq OWNED BY public.persons.id;


--
-- Name: project_candidates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_candidates (
    id bigint NOT NULL,
    project_id integer NOT NULL,
    person_id integer NOT NULL,
    stage character varying(24) DEFAULT 'joined'::character varying NOT NULL,
    stage_updated_at timestamp with time zone DEFAULT now() NOT NULL,
    reject_reason text,
    cv_sent_at timestamp with time zone,
    cv_note text,
    interview_at timestamp with time zone,
    offer_at timestamp with time zone,
    offer_salary numeric(10,0),
    onboard_at date,
    fee_amount numeric(12,0),
    split_note text,
    added_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT project_candidates_stage_check CHECK (((stage)::text = ANY ((ARRAY['joined'::character varying, 'cv_sent'::character varying, 'client_interview'::character varying, 'offer'::character varying, 'onboarded'::character varying, 'split_done'::character varying, 'rejected'::character varying])::text[])))
);


--
-- Name: project_candidates_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.project_candidates_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: project_candidates_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.project_candidates_id_seq OWNED BY public.project_candidates.id;


--
-- Name: project_members; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.project_members (
    project_id integer NOT NULL,
    user_id integer NOT NULL,
    role character varying(16) DEFAULT 'member'::character varying
);


--
-- Name: projects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.projects (
    id integer NOT NULL,
    code character varying(32) NOT NULL,
    name character varying(255) NOT NULL,
    client_company_id integer,
    client_contact_id integer,
    contract_id integer,
    industry character varying(64),
    function_name character varying(64),
    location character varying(64),
    salary_min numeric(10,0),
    salary_max numeric(10,0),
    headcount integer DEFAULT 1,
    priority character varying(8) DEFAULT 'B'::character varying,
    description text,
    requirement text,
    owner_id integer NOT NULL,
    status character varying(16) DEFAULT 'open'::character varying NOT NULL,
    opened_at date DEFAULT CURRENT_DATE NOT NULL,
    closed_at date,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT projects_priority_check CHECK (((priority)::text = ANY ((ARRAY['A'::character varying, 'B'::character varying, 'C'::character varying])::text[]))),
    CONSTRAINT projects_status_check CHECK (((status)::text = ANY ((ARRAY['open'::character varying, 'paused'::character varying, 'filled'::character varying, 'closed'::character varying])::text[])))
);


--
-- Name: projects_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.projects_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: projects_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.projects_id_seq OWNED BY public.projects.id;


--
-- Name: roles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.roles (
    id integer NOT NULL,
    code character varying(32) NOT NULL,
    name character varying(64) NOT NULL,
    data_scope character varying(16) DEFAULT 'project'::character varying NOT NULL,
    can_edit boolean DEFAULT false NOT NULL,
    can_manage_users boolean DEFAULT false NOT NULL,
    can_view_audit boolean DEFAULT false NOT NULL,
    can_view_contact boolean DEFAULT true NOT NULL,
    can_view_salary boolean DEFAULT false NOT NULL,
    can_export boolean DEFAULT false NOT NULL,
    can_approve_export boolean DEFAULT false NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    can_manage_dicts boolean DEFAULT false NOT NULL,
    CONSTRAINT roles_data_scope_check CHECK (((data_scope)::text = ANY ((ARRAY['all'::character varying, 'own'::character varying, 'team'::character varying, 'project'::character varying])::text[])))
);


--
-- Name: roles_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.roles_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: roles_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.roles_id_seq OWNED BY public.roles.id;


--
-- Name: sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sessions (
    id bigint NOT NULL,
    user_id integer NOT NULL,
    token_hash character(64) NOT NULL,
    ip_address character varying(64),
    user_agent text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone
);


--
-- Name: sessions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sessions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sessions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sessions_id_seq OWNED BY public.sessions.id;


--
-- Name: sources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.sources (
    id integer NOT NULL,
    stype character varying(24) NOT NULL,
    title character varying(255) NOT NULL,
    provider character varying(128),
    reliability smallint DEFAULT 3 NOT NULL,
    note text,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT sources_reliability_check CHECK (((reliability >= 1) AND (reliability <= 5))),
    CONSTRAINT sources_stype_check CHECK (((stype)::text = ANY ((ARRAY['own_contact'::character varying, 'licensed'::character varying, 'public_official'::character varying, 'unknown'::character varying, 'model_extracted'::character varying])::text[])))
);


--
-- Name: sources_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.sources_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: sources_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.sources_id_seq OWNED BY public.sources.id;


--
-- Name: stage_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.stage_logs (
    id bigint NOT NULL,
    pc_id bigint NOT NULL,
    from_stage character varying(24),
    to_stage character varying(24) NOT NULL,
    operator_id integer,
    note text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: stage_logs_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.stage_logs_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: stage_logs_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.stage_logs_id_seq OWNED BY public.stage_logs.id;


--
-- Name: tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tasks (
    id bigint NOT NULL,
    person_id integer,
    project_id integer,
    title character varying(255) NOT NULL,
    due_at timestamp with time zone,
    is_done boolean DEFAULT false NOT NULL,
    done_at timestamp with time zone,
    assignee_id integer,
    created_by integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: tasks_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.tasks_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: tasks_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.tasks_id_seq OWNED BY public.tasks.id;


--
-- Name: teams; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.teams (
    id integer NOT NULL,
    name character varying(64) NOT NULL,
    leader_id integer,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: teams_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.teams_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: teams_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.teams_id_seq OWNED BY public.teams.id;


--
-- Name: users; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.users (
    id integer NOT NULL,
    username character varying(64) NOT NULL,
    display_name character varying(64) NOT NULL,
    password_hash text NOT NULL,
    password_salt character varying(64) NOT NULL,
    role_id integer NOT NULL,
    team_id integer,
    is_active boolean DEFAULT true NOT NULL,
    must_change_pwd boolean DEFAULT false NOT NULL,
    failed_logins integer DEFAULT 0 NOT NULL,
    locked_until timestamp with time zone,
    last_login_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: users_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.users_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: users_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.users_id_seq OWNED BY public.users.id;


--
-- Name: attachments id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.attachments ALTER COLUMN id SET DEFAULT nextval('public.attachments_id_seq'::regclass);


--
-- Name: audit_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs ALTER COLUMN id SET DEFAULT nextval('public.audit_logs_id_seq'::regclass);


--
-- Name: client_contacts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contacts ALTER COLUMN id SET DEFAULT nextval('public.client_contacts_id_seq'::regclass);


--
-- Name: client_contracts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contracts ALTER COLUMN id SET DEFAULT nextval('public.client_contracts_id_seq'::regclass);


--
-- Name: companies id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies ALTER COLUMN id SET DEFAULT nextval('public.companies_id_seq'::regclass);


--
-- Name: dict_items id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_items ALTER COLUMN id SET DEFAULT nextval('public.dict_items_id_seq'::regclass);


--
-- Name: exports id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.exports ALTER COLUMN id SET DEFAULT nextval('public.exports_id_seq'::regclass);


--
-- Name: field_provenance id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.field_provenance ALTER COLUMN id SET DEFAULT nextval('public.field_provenance_id_seq'::regclass);


--
-- Name: industries id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.industries ALTER COLUMN id SET DEFAULT nextval('public.industries_id_seq'::regclass);


--
-- Name: match_notes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_notes ALTER COLUMN id SET DEFAULT nextval('public.match_notes_id_seq'::regclass);


--
-- Name: match_runs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_runs ALTER COLUMN id SET DEFAULT nextval('public.match_runs_id_seq'::regclass);


--
-- Name: org_units id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.org_units ALTER COLUMN id SET DEFAULT nextval('public.org_units_id_seq'::regclass);


--
-- Name: person_channels id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_channels ALTER COLUMN id SET DEFAULT nextval('public.person_channels_id_seq'::regclass);


--
-- Name: person_client_accounts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts ALTER COLUMN id SET DEFAULT nextval('public.person_client_accounts_id_seq'::regclass);


--
-- Name: person_contacts id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_contacts ALTER COLUMN id SET DEFAULT nextval('public.person_contacts_id_seq'::regclass);


--
-- Name: person_events id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_events ALTER COLUMN id SET DEFAULT nextval('public.person_events_id_seq'::regclass);


--
-- Name: person_experiences id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_experiences ALTER COLUMN id SET DEFAULT nextval('public.person_experiences_id_seq'::regclass);


--
-- Name: persons id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.persons ALTER COLUMN id SET DEFAULT nextval('public.persons_id_seq'::regclass);


--
-- Name: project_candidates id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates ALTER COLUMN id SET DEFAULT nextval('public.project_candidates_id_seq'::regclass);


--
-- Name: projects id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects ALTER COLUMN id SET DEFAULT nextval('public.projects_id_seq'::regclass);


--
-- Name: roles id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles ALTER COLUMN id SET DEFAULT nextval('public.roles_id_seq'::regclass);


--
-- Name: sessions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions ALTER COLUMN id SET DEFAULT nextval('public.sessions_id_seq'::regclass);


--
-- Name: sources id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sources ALTER COLUMN id SET DEFAULT nextval('public.sources_id_seq'::regclass);


--
-- Name: stage_logs id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stage_logs ALTER COLUMN id SET DEFAULT nextval('public.stage_logs_id_seq'::regclass);


--
-- Name: tasks id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks ALTER COLUMN id SET DEFAULT nextval('public.tasks_id_seq'::regclass);


--
-- Name: teams id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teams ALTER COLUMN id SET DEFAULT nextval('public.teams_id_seq'::regclass);


--
-- Name: users id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users ALTER COLUMN id SET DEFAULT nextval('public.users_id_seq'::regclass);


--
-- Name: app_config app_config_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.app_config
    ADD CONSTRAINT app_config_pkey PRIMARY KEY (key);


--
-- Name: attachments attachments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.attachments
    ADD CONSTRAINT attachments_pkey PRIMARY KEY (id);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: client_contacts client_contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contacts
    ADD CONSTRAINT client_contacts_pkey PRIMARY KEY (id);


--
-- Name: client_contracts client_contracts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contracts
    ADD CONSTRAINT client_contracts_pkey PRIMARY KEY (id);


--
-- Name: companies companies_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT companies_name_key UNIQUE (name);


--
-- Name: companies companies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT companies_pkey PRIMARY KEY (id);


--
-- Name: dict_items dict_items_dtype_name_parent_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_items
    ADD CONSTRAINT dict_items_dtype_name_parent_id_key UNIQUE (dtype, name, parent_id);


--
-- Name: dict_items dict_items_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_items
    ADD CONSTRAINT dict_items_pkey PRIMARY KEY (id);


--
-- Name: dict_types dict_types_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_types
    ADD CONSTRAINT dict_types_pkey PRIMARY KEY (code);


--
-- Name: exports exports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.exports
    ADD CONSTRAINT exports_pkey PRIMARY KEY (id);


--
-- Name: field_provenance field_provenance_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.field_provenance
    ADD CONSTRAINT field_provenance_pkey PRIMARY KEY (id);


--
-- Name: industries industries_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.industries
    ADD CONSTRAINT industries_name_key UNIQUE (name);


--
-- Name: industries industries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.industries
    ADD CONSTRAINT industries_pkey PRIMARY KEY (id);


--
-- Name: match_notes match_notes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_notes
    ADD CONSTRAINT match_notes_pkey PRIMARY KEY (id);


--
-- Name: match_notes match_notes_side_subject_id_target_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_notes
    ADD CONSTRAINT match_notes_side_subject_id_target_id_key UNIQUE (side, subject_id, target_id);


--
-- Name: match_runs match_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_runs
    ADD CONSTRAINT match_runs_pkey PRIMARY KEY (id);


--
-- Name: org_units org_units_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.org_units
    ADD CONSTRAINT org_units_pkey PRIMARY KEY (id);


--
-- Name: person_channels person_channels_person_id_province_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_channels
    ADD CONSTRAINT person_channels_person_id_province_key UNIQUE (person_id, province);


--
-- Name: person_channels person_channels_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_channels
    ADD CONSTRAINT person_channels_pkey PRIMARY KEY (id);


--
-- Name: person_client_accounts person_client_accounts_person_id_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts
    ADD CONSTRAINT person_client_accounts_person_id_name_key UNIQUE (person_id, name);


--
-- Name: person_client_accounts person_client_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts
    ADD CONSTRAINT person_client_accounts_pkey PRIMARY KEY (id);


--
-- Name: person_contacts person_contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_contacts
    ADD CONSTRAINT person_contacts_pkey PRIMARY KEY (id);


--
-- Name: person_events person_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_events
    ADD CONSTRAINT person_events_pkey PRIMARY KEY (id);


--
-- Name: person_experiences person_experiences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_experiences
    ADD CONSTRAINT person_experiences_pkey PRIMARY KEY (id);


--
-- Name: person_locks person_locks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_locks
    ADD CONSTRAINT person_locks_pkey PRIMARY KEY (person_id);


--
-- Name: person_skills person_skills_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_skills
    ADD CONSTRAINT person_skills_pkey PRIMARY KEY (person_id, skill);


--
-- Name: persons persons_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.persons
    ADD CONSTRAINT persons_pkey PRIMARY KEY (id);


--
-- Name: project_candidates project_candidates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates
    ADD CONSTRAINT project_candidates_pkey PRIMARY KEY (id);


--
-- Name: project_candidates project_candidates_project_id_person_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates
    ADD CONSTRAINT project_candidates_project_id_person_id_key UNIQUE (project_id, person_id);


--
-- Name: project_members project_members_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_pkey PRIMARY KEY (project_id, user_id);


--
-- Name: projects projects_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_code_key UNIQUE (code);


--
-- Name: projects projects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_pkey PRIMARY KEY (id);


--
-- Name: roles roles_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_code_key UNIQUE (code);


--
-- Name: roles roles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.roles
    ADD CONSTRAINT roles_pkey PRIMARY KEY (id);


--
-- Name: sessions sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_pkey PRIMARY KEY (id);


--
-- Name: sessions sessions_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_token_hash_key UNIQUE (token_hash);


--
-- Name: sources sources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_pkey PRIMARY KEY (id);


--
-- Name: stage_logs stage_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stage_logs
    ADD CONSTRAINT stage_logs_pkey PRIMARY KEY (id);


--
-- Name: tasks tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_pkey PRIMARY KEY (id);


--
-- Name: teams teams_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teams
    ADD CONSTRAINT teams_name_key UNIQUE (name);


--
-- Name: teams teams_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teams
    ADD CONSTRAINT teams_pkey PRIMARY KEY (id);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: users users_username_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_username_key UNIQUE (username);


--
-- Name: idx_attach_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_attach_entity ON public.attachments USING btree (entity_type, entity_id);


--
-- Name: idx_audit_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_action ON public.audit_logs USING btree (action);


--
-- Name: idx_audit_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_time ON public.audit_logs USING btree (created_at DESC);


--
-- Name: idx_audit_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_user ON public.audit_logs USING btree (user_id);


--
-- Name: idx_cc_company; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_cc_company ON public.client_contacts USING btree (company_id);


--
-- Name: idx_companies_industry; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_companies_industry ON public.companies USING btree (industry);


--
-- Name: idx_companies_is_client; Type: INDEX; Schema: public; Owner: -
--

-- 部分索引：客户列表与项目下拉只查 is_client = true，占位公司档案不进索引
CREATE INDEX idx_companies_is_client ON public.companies USING btree (is_client) WHERE is_client = true;


--
-- Name: idx_companies_industry_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_companies_industry_id ON public.companies USING btree (industry_id);


--
-- Name: idx_companies_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_companies_parent ON public.companies USING btree (parent_id);


--
-- Name: idx_contacts_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_contacts_hash ON public.person_contacts USING btree (value_hash);


--
-- Name: idx_contacts_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_contacts_person ON public.person_contacts USING btree (person_id);


--
-- Name: idx_dict_items_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_dict_items_active ON public.dict_items USING btree (dtype, is_active);


--
-- Name: idx_dict_items_dtype; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_dict_items_dtype ON public.dict_items USING btree (dtype, parent_id, sort_order);


--
-- Name: idx_events_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_events_person ON public.person_events USING btree (person_id, created_at DESC);


--
-- Name: idx_exp_company; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_exp_company ON public.person_experiences USING btree (company_id);


--
-- Name: idx_exp_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_exp_person ON public.person_experiences USING btree (person_id);


--
-- Name: idx_industries_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_industries_active ON public.industries USING btree (is_active);


--
-- Name: idx_industries_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_industries_parent ON public.industries USING btree (parent_id);


--
-- Name: idx_mn_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mn_lookup ON public.match_notes USING btree (side, subject_id, expires_at);


--
-- Name: idx_mr_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_mr_subject ON public.match_runs USING btree (side, subject_id, created_at DESC);


--
-- Name: idx_org_company; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_org_company ON public.org_units USING btree (company_id);


--
-- Name: idx_pc_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pc_person ON public.project_candidates USING btree (person_id);


--
-- Name: idx_pc_project_stage; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pc_project_stage ON public.project_candidates USING btree (project_id, stage);


--
-- Name: idx_pca_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pca_person ON public.person_client_accounts USING btree (person_id);


--
-- Name: idx_pch_person; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_pch_person ON public.person_channels USING btree (person_id);


--
-- Name: idx_persons_city; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_city ON public.persons USING btree (city);


--
-- Name: idx_persons_company; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_company ON public.persons USING btree (current_company_id);


--
-- Name: idx_persons_edu; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_edu ON public.persons USING btree (education_level);


--
-- Name: idx_persons_exp; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_exp ON public.persons USING btree (years_exp);


--
-- Name: idx_persons_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_name ON public.persons USING btree (name);


--
-- Name: idx_persons_owner; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_owner ON public.persons USING btree (owner_id);


--
-- Name: idx_persons_salary; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_salary ON public.persons USING btree (salary_current);


--
-- Name: idx_persons_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_persons_status ON public.persons USING btree (job_status);


--
-- Name: idx_projects_client; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_projects_client ON public.projects USING btree (client_company_id);


--
-- Name: idx_projects_owner; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_projects_owner ON public.projects USING btree (owner_id);


--
-- Name: idx_projects_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_projects_status ON public.projects USING btree (status);


--
-- Name: idx_prov_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_prov_entity ON public.field_provenance USING btree (entity_type, entity_id, field_name);


--
-- Name: idx_sessions_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_user ON public.sessions USING btree (user_id);


--
-- Name: idx_stagelog_pc; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_stagelog_pc ON public.stage_logs USING btree (pc_id);


--
-- Name: idx_tasks_assignee; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tasks_assignee ON public.tasks USING btree (assignee_id, is_done);


--
-- Name: uq_attach_sha; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_attach_sha ON public.attachments USING btree (sha256) WHERE (deleted_at IS NULL);


--
-- Name: audit_logs trg_audit_no_delete; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_audit_no_delete BEFORE DELETE ON public.audit_logs FOR EACH ROW EXECUTE FUNCTION public.audit_immutable();


--
-- Name: audit_logs trg_audit_no_update; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_audit_no_update BEFORE UPDATE ON public.audit_logs FOR EACH ROW EXECUTE FUNCTION public.audit_immutable();


--
-- Name: project_candidates trg_enforce_stage_log; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER trg_enforce_stage_log BEFORE UPDATE ON public.project_candidates FOR EACH ROW EXECUTE FUNCTION public.enforce_stage_log();


--
-- Name: attachments attachments_uploaded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.attachments
    ADD CONSTRAINT attachments_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.users(id);


--
-- Name: audit_logs audit_logs_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: client_contacts client_contacts_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contacts
    ADD CONSTRAINT client_contacts_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;


--
-- Name: client_contracts client_contracts_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.client_contracts
    ADD CONSTRAINT client_contracts_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;


--
-- Name: companies companies_industry_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT companies_industry_id_fkey FOREIGN KEY (industry_id) REFERENCES public.industries(id) ON DELETE SET NULL;


--
-- Name: companies companies_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.companies
    ADD CONSTRAINT companies_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.companies(id);


--
-- Name: dict_items dict_items_dtype_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_items
    ADD CONSTRAINT dict_items_dtype_fkey FOREIGN KEY (dtype) REFERENCES public.dict_types(code) ON DELETE CASCADE;


--
-- Name: dict_items dict_items_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.dict_items
    ADD CONSTRAINT dict_items_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.dict_items(id) ON DELETE CASCADE;


--
-- Name: exports exports_approver_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.exports
    ADD CONSTRAINT exports_approver_id_fkey FOREIGN KEY (approver_id) REFERENCES public.users(id);


--
-- Name: exports exports_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.exports
    ADD CONSTRAINT exports_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id);


--
-- Name: exports exports_requester_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.exports
    ADD CONSTRAINT exports_requester_id_fkey FOREIGN KEY (requester_id) REFERENCES public.users(id);


--
-- Name: field_provenance field_provenance_collected_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.field_provenance
    ADD CONSTRAINT field_provenance_collected_by_fkey FOREIGN KEY (collected_by) REFERENCES public.users(id);


--
-- Name: field_provenance field_provenance_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.field_provenance
    ADD CONSTRAINT field_provenance_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.sources(id);


--
-- Name: industries industries_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.industries
    ADD CONSTRAINT industries_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.industries(id) ON DELETE SET NULL;


--
-- Name: match_notes match_notes_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_notes
    ADD CONSTRAINT match_notes_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: match_runs match_runs_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.match_runs
    ADD CONSTRAINT match_runs_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: org_units org_units_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.org_units
    ADD CONSTRAINT org_units_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id) ON DELETE CASCADE;


--
-- Name: org_units org_units_parent_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.org_units
    ADD CONSTRAINT org_units_parent_id_fkey FOREIGN KEY (parent_id) REFERENCES public.org_units(id) ON DELETE CASCADE;


--
-- Name: person_channels person_channels_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_channels
    ADD CONSTRAINT person_channels_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_channels person_channels_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_channels
    ADD CONSTRAINT person_channels_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.sources(id);


--
-- Name: person_client_accounts person_client_accounts_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts
    ADD CONSTRAINT person_client_accounts_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id);


--
-- Name: person_client_accounts person_client_accounts_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts
    ADD CONSTRAINT person_client_accounts_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_client_accounts person_client_accounts_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_client_accounts
    ADD CONSTRAINT person_client_accounts_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.sources(id);


--
-- Name: person_contacts person_contacts_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_contacts
    ADD CONSTRAINT person_contacts_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_events person_events_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_events
    ADD CONSTRAINT person_events_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: person_events person_events_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_events
    ADD CONSTRAINT person_events_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_experiences person_experiences_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_experiences
    ADD CONSTRAINT person_experiences_company_id_fkey FOREIGN KEY (company_id) REFERENCES public.companies(id);


--
-- Name: person_experiences person_experiences_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_experiences
    ADD CONSTRAINT person_experiences_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_locks person_locks_locked_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_locks
    ADD CONSTRAINT person_locks_locked_by_fkey FOREIGN KEY (locked_by) REFERENCES public.users(id);


--
-- Name: person_locks person_locks_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_locks
    ADD CONSTRAINT person_locks_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: person_locks person_locks_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_locks
    ADD CONSTRAINT person_locks_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id);


--
-- Name: person_skills person_skills_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.person_skills
    ADD CONSTRAINT person_skills_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: persons persons_current_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.persons
    ADD CONSTRAINT persons_current_company_id_fkey FOREIGN KEY (current_company_id) REFERENCES public.companies(id);


--
-- Name: persons persons_merged_into_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.persons
    ADD CONSTRAINT persons_merged_into_fkey FOREIGN KEY (merged_into) REFERENCES public.persons(id);


--
-- Name: persons persons_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.persons
    ADD CONSTRAINT persons_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);


--
-- Name: project_candidates project_candidates_added_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates
    ADD CONSTRAINT project_candidates_added_by_fkey FOREIGN KEY (added_by) REFERENCES public.users(id);


--
-- Name: project_candidates project_candidates_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates
    ADD CONSTRAINT project_candidates_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: project_candidates project_candidates_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_candidates
    ADD CONSTRAINT project_candidates_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_members project_members_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: project_members project_members_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.project_members
    ADD CONSTRAINT project_members_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id) ON DELETE CASCADE;


--
-- Name: projects projects_client_company_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_client_company_id_fkey FOREIGN KEY (client_company_id) REFERENCES public.companies(id);


--
-- Name: projects projects_client_contact_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_client_contact_id_fkey FOREIGN KEY (client_contact_id) REFERENCES public.client_contacts(id);


--
-- Name: projects projects_contract_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_contract_id_fkey FOREIGN KEY (contract_id) REFERENCES public.client_contracts(id);


--
-- Name: projects projects_owner_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.projects
    ADD CONSTRAINT projects_owner_id_fkey FOREIGN KEY (owner_id) REFERENCES public.users(id);


--
-- Name: sessions sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sessions
    ADD CONSTRAINT sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: sources sources_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.sources
    ADD CONSTRAINT sources_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: stage_logs stage_logs_operator_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stage_logs
    ADD CONSTRAINT stage_logs_operator_id_fkey FOREIGN KEY (operator_id) REFERENCES public.users(id);


--
-- Name: stage_logs stage_logs_pc_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.stage_logs
    ADD CONSTRAINT stage_logs_pc_id_fkey FOREIGN KEY (pc_id) REFERENCES public.project_candidates(id) ON DELETE CASCADE;


--
-- Name: tasks tasks_assignee_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_assignee_id_fkey FOREIGN KEY (assignee_id) REFERENCES public.users(id);


--
-- Name: tasks tasks_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.users(id);


--
-- Name: tasks tasks_person_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_person_id_fkey FOREIGN KEY (person_id) REFERENCES public.persons(id) ON DELETE CASCADE;


--
-- Name: tasks tasks_project_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tasks
    ADD CONSTRAINT tasks_project_id_fkey FOREIGN KEY (project_id) REFERENCES public.projects(id) ON DELETE CASCADE;


--
-- Name: teams teams_leader_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.teams
    ADD CONSTRAINT teams_leader_fk FOREIGN KEY (leader_id) REFERENCES public.users(id);


--
-- Name: users users_role_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_role_id_fkey FOREIGN KEY (role_id) REFERENCES public.roles(id);


--
-- Name: users users_team_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_team_id_fkey FOREIGN KEY (team_id) REFERENCES public.teams(id);


--
-- PostgreSQL database dump complete
--


-- ============================================================
-- 公司深度档案 + 竞争对手关联（与 sql/004_company_profile.sql 相同）
-- 新装只执行 001+002，所以这里必须带上，否则新部署缺这两张表。
-- ============================================================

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
