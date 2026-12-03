"""业务路由汇总：迁移切换路由先注册，保证 /api/migration、/api/legacy 不被
通用 ``/api/{module}/{entry_id}`` 动态路由抢占；随后是所有模块共用的资源路由。"""
from __future__ import annotations

from app.routers import migration, resource

ROUTERS = [migration, resource]
