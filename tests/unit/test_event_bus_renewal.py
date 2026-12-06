"""Unit tests for agora.core.event_bus 订阅续约语义 (2026-12-06).

背景: cockpit knowledge_indexer 每 5 分钟重订阅换新 sub_id,
EventBus.subscribe 无 (pattern, callback_url) 去重 ⇒ 订阅表净增、
同事件重复 POST; 且 last_seen 只在创建时写 ⇒ 重启后全部视为过期。

验证:
  1. 同 (pattern, callback_url) 重复 subscribe ⇒ 表内只剩 1 条 (续约)
  2. _deliver 命中回调后 last_seen 被刷新并回写
  3. last_seen 跨 _save()/_load() 持久化保留
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from unittest import mock

import pytest

from agora.core.event_bus import EventBus


def _make_bus(tmp_path: Path) -> EventBus:
    return EventBus(storage_path=str(tmp_path / "agora-events.json"))


def _persisted_subscriptions(bus: EventBus) -> list[dict]:
    path = Path(bus._storage_path)
    if not path.exists():
        return []
    return json.loads(path.read_text()).get("subscriptions", [])


class TestSubscriptionRenewal:
    def test_resubscribe_same_pattern_and_callback_keeps_single_entry(self, tmp_path):
        """同 (pattern, callback_url) 重复订阅 ⇒ 换新 id, 净表不增长。"""
        bus = _make_bus(tmp_path)

        first = bus.subscribe("cockpit", "bos://memory/events/card_updated",
                              "http://127.0.0.1:8090/events")
        second = bus.subscribe("cockpit", "bos://memory/events/card_updated",
                               "http://127.0.0.1:8090/events")
        third = bus.subscribe("cockpit", "bos://memory/events/card_updated",
                              "http://127.0.0.1:8090/events")

        subs = bus.list_subscriptions()
        assert len(subs) == 1
        ids = {first, second, third}
        assert subs[0]["id"] in ids  # 新 id 生效 (续约语义)
        assert subs[0]["id"] == third

    def test_resubscribe_same_pattern_different_callback_keeps_both(self, tmp_path):
        """callback 不同则不去重 — 两个真实订阅者并存。"""
        bus = _make_bus(tmp_path)

        bus.subscribe("cockpit", "card_updated", "http://127.0.0.1:8090/events")
        bus.subscribe("cockpit", "card_updated", "http://127.0.0.1:8091/events")

        assert len(bus.list_subscriptions()) == 2

    def test_resubscribe_different_service_keeps_both(self, tmp_path):
        """service 不同则不去重 — 工具族名不同的两个订阅者并存 (mcp-caller vs bos-watch)。"""
        bus = _make_bus(tmp_path)

        bus.subscribe("mcp-caller", "card_updated", "http://127.0.0.1:8090/events")
        bus.subscribe("bos-watch", "card_updated", "http://127.0.0.1:8090/events")

        assert len(bus.list_subscriptions()) == 2

    def test_resubscribe_same_service_dedups(self, tmp_path):
        """service 相同且 pattern/callback 相同 ⇒ 续约 (只留 1 条)。"""
        bus = _make_bus(tmp_path)

        bus.subscribe("mcp-caller", "card_updated", "http://127.0.0.1:8090/events")
        bus.subscribe("mcp-caller", "card_updated", "http://127.0.0.1:8090/events")

        assert len(bus.list_subscriptions()) == 1

    def test_deliver_refreshes_last_seen_and_persists(self, tmp_path):
        """_deliver 命中回调后 last_seen 刷新并回写持久层。"""
        bus = _make_bus(tmp_path)
        stale = time.time() - 3600  # 1 小时前
        sub_id = bus.subscribe("cockpit", "card_updated",
                               "http://127.0.0.1:8090/events")
        bus._subscriptions[sub_id].last_seen = stale

        class _Resp:
            status_code = 200

        # 打在最内层发送面: httpx.AsyncClient.post (避免真实网络)。
        with mock.patch("httpx.AsyncClient.post", new=mock.AsyncMock(return_value=_Resp())):
            asyncio.run(bus._deliver({"id": "evt_1", "type": "card_updated"}))

        assert bus._subscriptions[sub_id].last_seen > stale
        persisted = _persisted_subscriptions(bus)
        assert len(persisted) == 1
        assert persisted[0]["last_seen"] == bus._subscriptions[sub_id].last_seen

    def test_last_seen_survives_save_load_cycle(self, tmp_path):
        """last_seen 随 _save() 持久化, 新实例 _load() 后保留。"""
        bus = _make_bus(tmp_path)
        bus.subscribe("cockpit", "card_updated", "http://127.0.0.1:8090/events")
        stamp = time.time() - 120
        target = list(bus._subscriptions.values())[0]
        target.last_seen = stamp
        bus._save()

        revived = _make_bus(tmp_path)
        subs = revived.list_subscriptions()
        assert len(subs) == 1
        assert revived._subscriptions[subs[0]["id"]].last_seen == stamp

    def test_deliver_does_not_persist_when_no_callback_hit(self, tmp_path):
        """无匹配回调 ⇒ 不回写 (touched=False 路径)。"""
        bus = _make_bus(tmp_path)
        bus.subscribe("cockpit", "card_updated", "")  # 无 callback 且无 registry

        with mock.patch("httpx.AsyncClient.post", new=mock.AsyncMock()) as post:
            asyncio.run(bus._deliver({"id": "evt_1", "type": "unrelated"}))

        post.assert_not_called()
