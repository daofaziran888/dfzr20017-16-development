"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import resource, business, screening

# screening 提供 /api/screening/... 专用路径，先注册避免被通用模块路径抢占。
ROUTERS = [business, screening, resource]
