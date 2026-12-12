# 固定来源

上游版本固定到 2026-12-09 可见的修订或文件摘要。

- OntoURL v1.1 评估仓库。LastDance500/OntoURL commit 571eb2c6770f339b7c4522f4c25e186ae9994abd，MIT。仓库列有任务拆分及 accuracy、triple-F1 等指标。https://github.com/LastDance500/OntoURL/tree/571eb2c6770f339b7c4522f4c25e186ae9994abd
- OntoURL 数据集。Hugging Face 修订 03449588a2c3b26ae330073a3b9be344dc83d4b0，数据集说明为 CC BY 4.0，并要求使用者检查各源本体许可。抽样 CSV 的实际字节摘要见 receipts/csv.json。https://huggingface.co/datasets/XiaoZhang98/OntoURL/tree/03449588a2c3b26ae330073a3b9be344dc83d4b0
- CIDOC CRM RDFS 7.1.3。文件声明版本 IRI 和 CC BY 4.0。原始字节 SHA-256 为 3f9c634092e34f65927ea73b6ac232cda724da927dd93ff9efb8624cfff562d2。该文件只在临时运行目录留存，实验通过 Noema 实际发布，不会作为产品数据随实验包分发。https://cidoc-crm.org/rdfs/7.1.3/CIDOC_CRM_v7.1.3.rdf
- LLM4BFO。标签 LLM4BFO_V1.0.1 指向 commit 9d7b0576cd5077ec2e29d061beb8108200958307，MIT。inputs/bfo-method.txt 从该提交的 ontology_core_multi_model.py 提取 build_prompt 和 BFO 文本，并将共同术语表去重、保留共同输出要求、把数据源许可从模板里的 CC0 改为 IAO 原始许可。原文件 SHA-256 为 d90c5900632510fb08ec7712d7e20832263451903d8bf39fa08a1e6ff0ca4b42。https://github.com/ISE-FIZKarlsruhe/LLM4BFO/tree/9d7b0576cd5077ec2e29d061beb8108200958307
- IAO。输入取自本仓库锁定的 IAO OWL 图，SHA-256 为 0f2155ff11a9ee31df406edf1bce9b0651c460b1a7dbcdfeb3a45f67db1d9207。项目所附许可为 CC BY 4.0。九个术语的 IRI 和直接父类见 reference/bfo.json，原始定义见 inputs/bfo.json。https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl

OntoURL 题目数据受 DATA_LICENSE.md 约束，生成数据在源本体许可范围内按 CC BY 4.0 使用。署名 Xiao Zhang、Huiyuan Lai、Qianru Meng、Johan Bos。该许可有别于评估代码的 MIT。选用的底层 RDF 由 FORTH-ICS 于 2024-02-13 制作，保留 CIDOC CRM 7.1.3 标识，本地只抽取英文标签和直接结构关系。方法提示的 MIT 通知保存在固定提交的 inputs/LLM4BFO-LICENSE.txt。IAO 的源定义沿用 Information Artifact Ontology 项目的署名和原始许可。
