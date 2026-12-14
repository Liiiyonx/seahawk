"""Check MCP token configuration without reading or printing secret files."""
import sys

from rnx11_full_acceptance import SECRET_ENV, load_secret_env

env = load_secret_env(SECRET_ENV)
if not env.get("SEASIGHT_MCP_SERVER_TOKEN"):
    print("SEASIGHT_MCP_SERVER_TOKEN is not configured")
    sys.exit(2)
print("SEASIGHT_MCP_SERVER_TOKEN is configured")
