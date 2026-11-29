/**
 * Cube 配置 —— 统一实例（销售/库存/财务/应收 + 整车 MOM）
 *
 * 注意：
 *   1. node_modules 通过 junction 复用销售版的安装（native 的 postinstall
 *      在受限环境会 spawn EPERM，不能重新 npm install）。
 *   2. 端口在 .env 里写 PORT=4000。
 *   3. 模型目录下每个 yml 各自独立、由各项目的 build_cube_model.py 生成，
 *      用 sync_model.py 同步过来 —— 改口径永远去各项目的语义 YAML 改。
 *   4. ⚠️ 故障域合并：任何一个 yml 语法错误会导致整个实例编译失败（全套一起挂），
 *      所以同步脚本会先逐个校验 YAML 可解析再落盘。
 *
 * ── 多数据源 ────────────────────────────────────────────
 * 默认数据源是 Doris（dwh_dwd/dws/ads），走 .env 里的 CUBEJS_DB_*。
 * 整车 MOM 的数据在另一个 MySQL（生产从库），它的 cube 里写了 dataSource: mom，
 * 由下面的 driverFactory 路由过去。
 *
 * 为什么不用 CUBEJS_DS_<NAME>_* 那套环境变量：开源版（file-based model）不认，
 * 实测请求仍然打到默认数据源 —— 报错是 "Database [deepway-mom] does not exist"，
 * 而这句话是 **Doris** 在报，说明根本没切库。所以改成 driverFactory 显式构造。
 */
module.exports = {
  // 内网环境，关闭遥测
  telemetry: false,

  // 模型目录
  schemaPath: 'model',

  // 不开预聚合
  preAggregationsSchema: 'pre_aggregations',

  driverFactory: ({ dataSource }) => {
    if (dataSource !== 'mom') {
      // 注意：这个版本的 Cube **不接受** undefined（会报
      // "Unexpected CreateOptions.driverFactory result value"），
      // 默认数据源必须显式构造一份配置，从 CUBEJS_DB_* 读。
      return {
        type: process.env.CUBEJS_DB_TYPE || 'mysql',
        host: process.env.CUBEJS_DB_HOST,
        port: Number(process.env.CUBEJS_DB_PORT || 9030),
        database: process.env.CUBEJS_DB_NAME,
        user: process.env.CUBEJS_DB_USER,
        password: process.env.CUBEJS_DB_PASS,
        maxPoolSize: Number(process.env.CUBEJS_DB_MAX_POOL || 8),
      };
    }
    // MOM 库名带连字符（deepway-mom），这里原样传；
    // SQL 里引用要写成 `deepway-mom`.表名，由模型文件负责
    return {
      type: 'mysql',
      host: process.env.MOM_DB_HOST,
      port: Number(process.env.MOM_DB_PORT || 3306),
      database: process.env.MOM_DB_NAME,
      user: process.env.MOM_DB_USER,
      password: process.env.MOM_DB_PASS,
      connectionTimeout: 30000,
      maxPoolSize: 4,
    };
  },
};
