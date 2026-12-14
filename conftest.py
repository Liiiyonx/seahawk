"""Root pytest configuration.

Keeps test collection inside the real source trees (backend/ edge/ ml/
scripts/). The repo root also holds derived copies and working archives
(zipped-submission review copies, staging builds, scratch dirs) that must
never be collected: their duplicated modules break collection with import
mismatches, and running tests inside them would test stale copies.

``collect_ignore_glob`` is used instead of pytest.ini ``norecursedirs`` so
the patterns stay ASCII-safe (ini files go through locale decoding on
Chinese Windows) and can cover the non-ASCII archive directory names.
"""

collect_ignore_glob = [
    "verify_zip_*",
    "old_zip_review",
    "old_zip_review/*",
    "submission_build",
    "submission_build/*",
    "_work",
    "_work/*",
    ".work",
    ".work/*",
    "tmp",
    "tmp/*",
    "restyle_work",
    "restyle_work/*",
    "unused_package_copies",
    "unused_package_copies/*",
    "review_render",
    "review_contact_sheets",
    "deliverables",
    "dist",
    "dist/*",
    "artifacts",
    "artifacts/*",
    "*存档*",
    "*存档*/*",
    "项目文档",
    "项目文档/*",
    # 第三方/课程资料：机械臂厂商源码与树莓派资料自带 test_*.py，
    # 且依赖厂商私有模块，收集即报 ModuleNotFoundError。
    "机械臂源码",
    "机械臂源码/*",
    "树莓派总线舵机机械臂和麦轮底盘相关资料",
    "树莓派总线舵机机械臂和麦轮底盘相关资料/*",
    "Movelt文档",
    "Movelt文档/*",
    "Java实验报告",
    "Java实验报告/*",
]
