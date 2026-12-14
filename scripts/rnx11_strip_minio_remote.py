"""远端执行:从 docker-compose.prod.yml 删除 minio 与 minio-init 服务块。"""
from pathlib import Path

p = Path("/opt/seasight/docker-compose.prod.yml")
lines = p.read_text().splitlines()
out = []
skip = None
for line in lines:
    if line.startswith("  minio:") or line.startswith("  minio-init:"):
        skip = line.strip().rstrip(":").strip()
        continue
    if skip:
        # 服务块结束:遇到下一个两级缩进的服务键(如 "  go2rtc:")或顶级行
        stripped = line.strip()
        if stripped and not line.startswith("    ") and not line.startswith("      ") and (line.startswith("  ") is False or ":" in line and line.startswith("  ") and not line.startswith("   ")):
            if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
                skip = None
                out.append(line)
                continue
            if not line.startswith("  "):
                skip = None
                out.append(line)
                continue
        continue
    out.append(line)
p.write_text("\n".join(out) + "\n")
text = "\n".join(out)
assert "minio-init:" not in text, "minio-init still present"
assert text.count("minio/minio") == 0, "minio images still referenced"
print("minio services stripped, lines now:", len(out))
