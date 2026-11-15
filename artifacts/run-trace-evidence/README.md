# R-KN-14 统一 run trace 真实验收证据（2026-11-15）

后端：http://localhost:18000（docker compose seasight-backend，重建后实测）
链路：`POST /knowledge/qa`（as_of 时点问答）→ 4 步哈希链落库 `t_knowledge_run_trace`
→ `POST /knowledge/runs/{run_id}/replay` 离线回放（**不调用模型**）。

## 证据清单

| 文件 | 内容 | 关键结论 |
| --- | --- | --- |
| qa_success_raw.json | 成功 run 请求响应 | run_id=`run_20261115120143_b17094d4`，channel=llm，cited=[1]，audit=verified |
| success_run_trace.json | 该 run 的 trace 详情 | 4 步全 ok：retrieval 155ms → model 1028ms → audit 24ms → traceability 29ms；chain_hash=417cbefe… |
| success_run_replay.json | 离线回放 #1 | verdict=pass，chain_intact=true，retrieval/audit/traceability 复算全部 reproduced=true，**model_recalled=false** |
| decision_create_resp.json | 决策创建（挂 run_id） | trace_id=`dtr_20261115120339_3cefcdf4`，决策写入 run trace |
| success_run_replay_with_decision.json | 追加 decision 步骤后的回放 | 5 步链（+decision），重算链根后仍 chain_intact=true、verdict=pass |
| qa_failure_raw.json | 失败 run（真实故障注入） | LLM 端点临时指向不可达端口 → channel=degraded，run_id=`run_20261115120217_d4fd1616` |
| failure_run_trace.json | 失败 run trace | status=**failed**，steps=[retrieval ok, model **failed**(连接失败原因留痕)]，降级输出如实注明"不作为政策依据" |
| failure_run_replay.json | 失败 run 回放 | status=failed 如实显示（不伪装成功），chain_intact=true，retrieval_reproduced=true，model_recalled=false |

## 验收口径（对齐旗舰主线"全链路回放"）

1. ✅ 一次真实成功 run、一次真实失败 run（故障注入：`KNOWLEDGE_LLM_BASE_URL`→不可达端口，验后已恢复）
2. ✅ 回放不调用模型（replay 响应 `model_recalled=false` 为硬字段；检索/审计/回溯确定性复算）
3. ✅ 成功 run 显示成功、失败 run 必须显示失败
4. ✅ 步骤可逐项点击溯源：每步 input_hash/output_hash/耗时/引用资产版本
5. ✅ 决策与 run 互链：DecisionCreate.run_id → decision 步骤追加 + 链根重算
6. ✅ 篡改检出：单测 test_replay_detects_tampered_steps（改链上 output_hash → verdict=mismatch）

## 复现

```bash
# 成功 run（时点问答）
curl -X POST http://localhost:18000/api/v1/knowledge/qa -H 'Content-Type: application/json' \
  -d '{"query":"2026年8月16日起船舶防污设备有什么要求？","retrieval_mode":"lexical","limit":5,"as_of":"2026-08-16T00:00:00+08:00"}'
# 回放（不调模型）
curl -X POST http://localhost:18000/api/v1/knowledge/runs/{run_id}/replay
# 决策互链
curl -X POST http://localhost:18000/api/v1/knowledge/decisions -H "Authorization: Bearer $TOKEN" \
  -d '{"question":"…","run_id":"…","evidence":[…]}'
# 单测
.venv/Scripts/python.exe -m pytest backend/tests/test_knowledge_run_trace.py -q
```
