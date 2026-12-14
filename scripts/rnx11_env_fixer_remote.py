"""远端执行:确保 compose 引用的所有变量在 .env.production 中非空(v3)。"""
import re
import sys

from rnx11_full_acceptance import SECRET_ENV, load_secret_env
from pathlib import Path

compose = Path("/opt/seasight/docker-compose.prod.yml").read_text()
needed = sorted(set(re.findall(r"\$\{([A-Z_][A-Z_0-9]+)", compose)))

secret_env = load_secret_env(SECRET_ENV)
required_secrets = (
    "REDIS_PASSWORD", "MQTT_PASSWORD", "MQTT_DASHBOARD_PASSWORD",
    "MQTT_BACKEND_PASSWORD", "MINIO_ACCESS_KEY", "MINIO_SECRET_KEY",
    "SECRET_KEY", "POSTGRES_PASSWORD", "SEASIGHT_MCP_SERVER_TOKEN",
    "SEASIGHT_API_USERNAME", "SEASIGHT_API_PASSWORD", "SEASIGHT_API_TOKEN",
)
missing = [name for name in required_secrets if not secret_env.get(name)]
if missing:
    print("missing required service configuration")
    sys.exit(2)

def require_secret(name):
    return secret_env[name]

defaults = {
    "REDIS_PASSWORD": require_secret("REDIS_PASSWORD"),
    "MQTT_HOST": "emqx", "MQTT_PORT": "1883",
    "MQTT_USERNAME": "seasight-emqx", "MQTT_PASSWORD": require_secret("MQTT_PASSWORD"),
    "MQTT_CLIENT_ID": "seasight-prod", "MQTT_TOPIC_PREFIX": "seasight",
    "MQTT_BIND_ADDR": "0.0.0.0", "MQTT_WS_PORT": "8083",
    "MQTT_DASHBOARD_PORT": "18083", "MQTT_DASHBOARD_USER": "seasight-admin",
    "MQTT_DASHBOARD_PASSWORD": require_secret("MQTT_DASHBOARD_PASSWORD"),
    "MQTT_BACKEND_USERNAME": "seasight-backend",
    "MQTT_BACKEND_PASSWORD": require_secret("MQTT_BACKEND_PASSWORD"),
    "MINIO_ENDPOINT": "minio:9000", "MINIO_ACCESS_KEY": require_secret("MINIO_ACCESS_KEY"),
    "MINIO_SECRET_KEY": require_secret("MINIO_SECRET_KEY"),
    "MINIO_BUCKET_EVENTS": "seasight-events", "MINIO_SECURE": "false",
    "STREAM_BASE_URL": "https://seasight-demo.local",
    "STREAM_PUBLIC_BASE_URL": "https://seasight-demo.local",
    "AI_SERVICE_URL": "http://ai-service:8081", "AI_MODEL_VERSION": "stub",
    "SECRET_KEY": require_secret("SECRET_KEY"),
    "ACCESS_TOKEN_EXPIRE_MINUTES": "120",
    "APP_NAME": "Oceanus", "APP_ENV": "production", "DEBUG": "false", "API_V": "/api/v1",
    "POSTGRES_HOST": "postgres", "POSTGRES_PORT": "5432", "POSTGRES_DB": "seasight",
    "POSTGRES_USER": "seasight", "POSTGRES_PASSWORD": require_secret("POSTGRES_PASSWORD"),
    "POSTGRES_CONNECT_TIMEOUT_SECONDS": "10",
    "REDIS_HOST": "redis", "REDIS_PORT": "6379", "REDIS_DB": "0",
    "AGENT_MODEL_ADAPTER_ENABLED": "false",
    "AGENT_REQUIRE_APPROVAL_FOR_WRITE": "false",
    "AGENT_PERSISTENT_REPOSITORY_ENABLED": "false",
    "BACKGROUND_WORKERS_ENABLED": "false",
    "SEASIGHT_MCP_ALLOW_WRITES": "false",
    "SEASIGHT_MCP_SERVER_TOKEN": require_secret("SEASIGHT_MCP_SERVER_TOKEN"),
    "SEASIGHT_API_BASE_URL": "http://backend:8000/api/v1",
    "SEASIGHT_API_USERNAME": require_secret("SEASIGHT_API_USERNAME"),
    "SEASIGHT_API_PASSWORD": require_secret("SEASIGHT_API_PASSWORD"),
    "SEASIGHT_API_TOKEN": require_secret("SEASIGHT_API_TOKEN"),
    "SEASIGHT_API_REFRESH_SKEW_SECONDS": "60",
    "SEASIGHT_MCP_PUBLIC_URL": "http://192.168.0.182:8100/mcp",
    "NEXENT_MCP_BIND_ADDR": "0.0.0.0", "NEXENT_MCP_PORT": "8100",
    "KNOWLEDGE_LLM_ENABLED": "false",
    "CORS_ORIGINS": "https://seasight-demo.local,http://localhost:5173",
    "HTTP_PORT": "18000",
    "VITE_BASE_PATH": "/", "VITE_DEMO_ACCOUNTS": "true", "VITE_TMAP_PROXY_URL": "https://seasight-demo.local",
}

envp = Path("/opt/seasight/.env.production")
lines = envp.read_text().splitlines()
out = []
filled_empty = []
for line in lines:
    if "=" in line and not line.startswith("#"):
        key, val = line.split("=", 1)
        key = key.strip()
        if key in needed and not val.strip():
            out.append(f"{key}={defaults.get(key, 'seasight-prod-default')}")
            filled_empty.append(key)
            continue
    out.append(line)
have = set()
for line in out:
    if "=" in line and not line.startswith("#"):
        have.add(line.split("=", 1)[0].strip())
missing = [n for n in needed if n not in have and n != "HOSTNAME"]
out += [f"{n}={defaults.get(n, 'seasight-prod-default')}" for n in missing]
envp.write_text("\n".join(out) + "\n")
print("filled empty:", filled_empty)
print("added missing:", missing)
print("env keys now:", len(out))
