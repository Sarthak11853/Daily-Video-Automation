"""Phone commands: /publish retry, resend pending, forgiving secrets."""
import json
import os

from conftest import FakeTelegram, FakePublisher
from test_publish import _video

from dva.approval.bot import ApprovalBot
from dva.pipeline import Pipeline


def test_secret_forgives_quotes_spaces_and_bearer(cfg, monkeypatch):
    monkeypatch.setenv("X_TOKEN", "  'Bearer IGAAabc123'\n")
    assert cfg.secret("X_TOKEN") == "IGAAabc123"
    monkeypatch.setenv("X_TOKEN", 'Bearer "IGAAxyz" ')
    assert cfg.secret("X_TOKEN") == "IGAAxyz"


def test_publish_command_retries_newest_unpublished(cfg, db, tmp_path):
    tg = FakeTelegram()
    pipe = Pipeline(cfg, db, telegram=tg, publisher=FakePublisher(db))
    bot = ApprovalBot(pipe)
    bot.jobs = type("Sync", (), {"submit": lambda self, fn: fn()})()
    assert "no video waiting" in pipe.republish()
    vid = _video(db, tmp_path)                       # approved but publishing failed earlier
    bot.handle_message({"message_id": 1, "chat": {"id": 42}, "text": "/publish"})
    assert db.get_video(vid)["status"] == "published"
    assert any("Publishing" in m[1] for m in tg.sent if m[0] == "msg")
    assert "already published" in pipe.republish(vid)


def test_resend_pending_lists_unpublished(cfg, db, tmp_path):
    pipe = Pipeline(cfg, db, telegram=FakeTelegram(), publisher=FakePublisher(db))
    vid = _video(db, tmp_path)
    assert f"#{vid}" in pipe.resend_pending()
