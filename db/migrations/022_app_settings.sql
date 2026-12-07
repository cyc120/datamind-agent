-- ============================================================
-- 022_app_settings.sql — 模型接入配置持久化表（从运行期 DDL 收口到正式迁移）
-- 归属 datamind_app；包含上游模型密钥与敏感请求头，显式拒绝 PUBLIC 与 readonly_user。
-- ============================================================

CREATE TABLE IF NOT EXISTS app_settings (
    setting_key VARCHAR(64) PRIMARY KEY,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

REVOKE ALL ON app_settings FROM PUBLIC, readonly_user;
