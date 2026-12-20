"""Integration tests for health and readiness endpoints."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration


class TestHealthEndpoints:
    async def test_root_health(self, client) -> None:
        resp = await client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "ok"
        assert data["service"] == "ai-signal"
        assert "version" in data
        assert "environment" in data

    async def test_liveness(self, client) -> None:
        resp = await client.get("/health/live")
        assert resp.status_code == 200
        assert resp.json() == {"status": "alive"}

    async def test_readiness_all_ready(self, client) -> None:
        resp = await client.get("/health/ready")
        assert resp.status_code == 200
        data = resp.json()
        assert data["ready"] is True
        assert data["checks"]["database"] == "ready"
        assert data["checks"]["config"] == "ready"

    async def test_health_db(self, client) -> None:
        resp = await client.get("/health/db")
        assert resp.status_code == 200
        data = resp.json()
        assert data["database"] == "healthy"
        assert "database_url" in data
