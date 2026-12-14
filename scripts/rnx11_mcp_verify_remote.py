"""远端执行:MCP initialize + tools/list + knowledge_search 全链路验证(带 token)。"""
import json
import urllib.request
from pathlib import Path

env = {}
for line in Path("/opt/seasight/.env.production").read_text().splitlines():
    if "=" in line and not line.startswith("#"):
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip()

TOKEN = env.get("SEASIGHT_MCP_SERVER_TOKEN", "")
print("token-len:", len(TOKEN), "| api-user:", env.get("SEASIGHT_API_USERNAME"))


SESSION = {"id": ""}


def mcp(payload: dict) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {TOKEN}",
    }
    if SESSION["id"]:
        headers["mcp-session-id"] = SESSION["id"]
    req = urllib.request.Request(
        "http://127.0.0.1:8100/mcp",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        sid = resp.headers.get("mcp-session-id")
        if sid:
            SESSION["id"] = sid
        raw = resp.read().decode()
    for line in raw.splitlines():
        if line.startswith("data:"):
            return json.loads(line[5:])
    return json.loads(raw)


init = mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}}})
print("initialize:", json.dumps(init.get("result", init), ensure_ascii=False)[:200])

tools = mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
names = [t["name"] for t in tools.get("result", {}).get("tools", [])]
print("tools:", len(names), "| knowledge_search present:", "knowledge_search" in names)

if "knowledge_search" in names:
    search = mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "knowledge_search", "arguments": {"query": "海漂垃圾治理", "limit": 3}}})
    content = search.get("result", {}).get("content", [])
    text = content[0].get("text", "") if content else ""
    print("knowledge_search hit:", text[:260])
