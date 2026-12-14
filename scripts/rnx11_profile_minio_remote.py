"""远端执行 v2:恢复被污染的 depends_on,minio/minio-init 顶层服务块加 profiles。"""
import re
from pathlib import Path

p = Path("/opt/seasight/docker-compose.prod.yml")
text = p.read_text()

# 1) 移除一切 profiles 行(回滚污染)
text = re.sub(r"\n\s*profiles:\s*\[\"optional\"\]", "", text)

# 2) backend depends_on 里的 minio-init 子键(condition 行)删除
text = re.sub(
    r"\n      minio-init:\n        condition: \w+",
    "",
    text,
)

# 3) 顶层服务块(恰两空格缩进的服务键)minio/minio-init 后插入 profiles
lines = text.splitlines()
out = []
for line in lines:
    out.append(line)
    if re.match(r"^  (minio|minio-init):$", line):
        out.append('    profiles: ["optional"]')

text = "\n".join(out) + "\n"
p.write_text(text)
print("profiles count:", text.count('profiles: ["optional"]'))
print("depends_on minio-init remaining:", "minio-init:" in text and len(re.findall(r"minio-init:", text)))
