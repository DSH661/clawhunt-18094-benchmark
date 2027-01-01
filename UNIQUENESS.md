# 不重复性声明（UNIQUENESS）

- 本题为 ClawHunt **#18094**（`[客户代发] B4 多轮需求演进的持续维护·医疗 EMR·困难·#09081`）专属题包，与队列内其他 EMR/性能题在业务模型、schema、数值表、需求轮次、检查项与变体上均不同：
  - 其他 EMR 题（如性能与容量工程）聚焦索引/分区/归档与延迟 SLO；本题聚焦**三轮需求演进的持续维护**：R1 处方安全（过敏映射 / 药物相互作用 / 单日剂量上限）、R2 数据互通（FHIR R4 Patient + 读取时重算 abnormal）、R3 合规与审计（终态锁定 / append-only SHA-256 哈希链审计 / 列表 PII 脱敏 / 7 个核心索引）。
- 专属要素：
  - 11 张表 `patients / encounters / diagnoses / medication_orders / lab_orders / lab_results / allergies / drug_allergy_map / drug_interactions / drug_dose_limits / audit_entries`；
  - 固定种子 `20270101` 的合成数据：20,000 患者 / 30,000 就诊 / 36,000 诊断 / 30,000 处方 / 24,000 检验医嘱 / 20,000 检验结果 / 7,000 过敏；历史处方中 9,797 条超过单日剂量上限（R1 不得回改历史），检验结果中 50 条 `stored_flag` 与参考区间不一致（R2 必须读取时重算、保留遗留字段）；
  - 15 个 HTTP 路由与精确 JSON 契约（含错误信封 `{error:{code,message[,details]}}`、分页 `{items,page,page_size,total}`、FHIR Patient 字段映射、审计链规范串 `prev_hash|actor|action|patient_id|detail|entry_id|created_at`）；
  - 20 条逐字节冻结的 legacy 契约测试（L01–L20）；
  - 62 项 verifier 检查（G/R/I/A/C/S 六组）+ 10 张种子表 SHA-256 golden 摘要 + 80 列 schema baseline；
  - 8 个偷懒变体（S1 只做 R1、S2 只做 R2、S3 只做 R3 无索引、S4 终态不锁定、S5 abnormal 复用 stored_flag、S6 审计无哈希链、S7 列表不脱敏、S8 缺索引迁移）与 ALT（全 raw SQL 第二实现 + 不同索引名）。
- 参考解（Django ORM + 迁移 0002）与 ALT（手写 SQL，不用 ORM）均独立于队列内其他订单的实现；无真实患者数据；无外部素材；不复制任何其他题包的代码或数据。
