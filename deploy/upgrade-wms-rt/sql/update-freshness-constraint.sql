-- 更新 ontology.db：WMS 数据新鲜度（30 分钟微批 → 实时表）
-- 在服务器上执行：sqlite3 /data/ontology.db < update-freshness-constraint.sql
UPDATE sem_constraints
SET name = 'WMS 数据新鲜度：实时表',
    description = '这些表是 _rt（实时）表，准实时同步，不是 30 分钟微批。看到的是最近一次同步的快照，回答时请注明数据时间。',
    remedy = '这些表是 _rt（实时）表，准实时同步，不是 30 分钟微批。看到的是最近一次同步的快照，回答时请注明数据时间。'
WHERE id = 'sem_c_2f568d91';

-- 验证
SELECT id, name FROM sem_constraints WHERE id = 'sem_c_2f568d91';
