"""平台新建的指标定义。

## 为什么需要一张表

Cube 的模型是 **YAML 文件**，平台新建指标等于往文件里写东西。文件有三个问题：

1. **没有历史** —— 改错了无法回退（只能靠 .bak 文件）
2. **看不出来源** —— 分不清哪个指标是人手写的、哪个是平台建的
3. **可能是生成产物** —— 现有 6 个 yml 都由 `build_cube_model.py` 从
   `*_semantic.yaml` 生成，重新生成会**覆盖掉**平台写进去的东西

所以平台把"我写了什么"记在数据库里：

· 能列出/删除只由平台创建的指标，不会误删人写的
· 生成产物被重新生成后，可以按这份记录**重新施加**
· 谁在什么时候建的、改的，可追溯

这是审计账本，不是第二份口径——口径的唯一真相仍然是 YAML。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.utils.identifiers import gen_uuid


class MetricDefinition(Base):
    __tablename__ = "metric_definitions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    cube_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    measure_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), default="")

    # 写入哪个文件（相对 CUBE_MODEL_DIR）
    file_name: Mapped[str] = mapped_column(String(200), nullable=False)
    # 该文件是否是 build_cube_model.py 的生成产物
    generated_file: Mapped[bool] = mapped_column(default=False)

    # 完整请求体，用于重建 YAML 片段（含 sql / type / description / meta / 维度）
    payload_json: Mapped[dict | None] = mapped_column(JSON)
    # 实际写进文件的那段 YAML 文本，删除时按它精确匹配移除
    yaml_snippet: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[str] = mapped_column(String(20), default="active")  # active / deleted

    created_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "cube": self.cube_name,
            "measure": self.measure_name,
            "title": self.title,
            "fileName": self.file_name,
            "generatedFile": bool(self.generated_file),
            "status": self.status,
            "createdBy": self.created_by,
            "createdAt": self.created_at.isoformat() if self.created_at else None,
            "updatedAt": self.updated_at.isoformat() if self.updated_at else None,
        }
