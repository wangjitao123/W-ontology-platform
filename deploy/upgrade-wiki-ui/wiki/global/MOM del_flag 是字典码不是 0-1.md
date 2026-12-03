---
id: mom-del-flag-dict
title: MOM del_flag 是字典码不是 0/1
summary: del_flag 取值是字典码：100102001=正常 / 100102002=已删除（不是 1/-1）
tags:
- del_flag
- 已删除
- 过滤删除
- 有效数据
- 口径
- 指标
metrics:
- P01
- P02
sl_refs:
- mom_output
severity: warn
usage_mode: always
source: ontology.db#sem_c_523a2a15
---

del_flag 取值是字典码：100102001=正常 / 100102002=已删除（不是 1/-1）。写成 del_flag=0 会查出空集。另外 base_material 的 del_flag 全为 NULL(43,931 行)，过滤要写 IFNULL(del_flag,'100102001')='100102001'。
