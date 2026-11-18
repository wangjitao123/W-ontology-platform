/**
 * Cube 配置 —— 统一实例（销售/库存/财务/应收）
 *
 * 注意：
 *   1. node_modules 通过 junction 复用销售版的安装（native 的 postinstall
 *      在受限环境会 spawn EPERM，不能重新 npm install）。
 *   2. 端口在 .env 里写 PORT=4000。
 *   3. 模型目录下四个 yml 各自独立、由四个项目的 build_cube_model.py 生成，
 *      用 sync_model.py 同步过来 —— 改口径永远去各项目的语义 YAML 改。
 *   4. ⚠️ 故障域合并：任何一个 yml 语法错误会导致整个实例编译失败（四套一起挂），
 *      所以同步脚本会先逐个校验 YAML 可解析再落盘。
 */
module.exports = {
  // 内网环境，关闭遥测
  telemetry: false,

  // 模型目录
  schemaPath: 'model',

  // 不开预聚合
  preAggregationsSchema: 'pre_aggregations',
};
