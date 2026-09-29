"""Tests for agora voice.py (BET-Y2Q1-T2-01): polish, sorting, honest ASR failure."""

from __future__ import annotations

from agora.server.tools_bos.voice import ingest_memo, polish, transcribe


def test_polish_removes_fillers_and_keeps_content():
    raw = "呃 那个 我们就是说要落实那个数据迁移，嗯 下周前完成。"
    result = polish(raw)
    assert "呃" not in result["polished"] and "那个" not in result["polished"]
    assert "数据迁移" in result["polished"]
    assert result["kind"] == "task_list"
    assert result["task_items"] and result["task_items"][0]["deadline"]


def test_polish_essay_classification():
    result = polish(
        "今天看了架构评审的记录，有些想法。微服务的边界还是要按团队规模来定。"
    )
    assert result["kind"] == "essay"
    assert "微服务" in result["essay"]


def test_extract_time_and_owner():
    result = polish("Principal 负责复审方案，周五前反馈。")
    assert result["owners"] == ["Principal"]
    assert "周五前" in result["time_mentions"]


def test_transcribe_missing_audio_honest():
    result = transcribe("/nonexistent/audio.wav")
    assert result["ok"] is False and result["error_code"] == "audio_not_found"


def test_ingest_memo_needs_asr_backend_honest(tmp_path):
    fake = tmp_path / "a.wav"
    fake.write_bytes(b"fake")
    result = ingest_memo(fake, engine="__nonexistent__")
    # 引擎强制不存在 → 诚实失败，绝不伪造文本
    assert result["ok"] is False
    assert result["error_code"] == "needs_asr_backend"
    assert "安装" in result.get("install_hint", "") or "权重" in result.get(
        "detail", ""
    )


def test_transcribe_falls_back_to_gateway_without_local_engine(tmp_path, monkeypatch):
    import agora.server.tools_bos.voice as voice

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(voice, "_detect_engines", list)
    monkeypatch.setattr(voice, "_transcribe_gateway", lambda p: "下周三开评审会")
    result = transcribe(audio)
    assert result["ok"] is True and result["engine"] == "gateway"
    assert result["text"] == "下周三开评审会"


def test_transcribe_gateway_failure_stays_honest(tmp_path, monkeypatch):
    import agora.server.tools_bos.voice as voice

    audio = tmp_path / "a.wav"
    audio.write_bytes(b"RIFF")
    monkeypatch.setattr(voice, "_detect_engines", list)

    def boom(_p):
        raise OSError("gateway down")

    monkeypatch.setattr(voice, "_transcribe_gateway", boom)
    result = transcribe(audio)
    assert result["ok"] is False and result["error_code"] == "needs_asr_backend"


def test_polish_splits_sentences_on_one_line():
    """门面 ASR 输出单行: 按句读切分, 不能整段当一条任务。"""
    result = polish(
        "第一，下周三开评审会，小王负责准备材料。第二，周五前完成文档更新。第三，月底前采购服务器。"
    )
    assert len(result["task_items"]) == 3


class _FakeResp:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        pass

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class _FakeClient:
    content = ""

    def __init__(self, *a, **kw):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def post(self, *a, **kw):
        return _FakeResp(self.content)


def _patch_llm(monkeypatch, content):
    import httpx

    _FakeClient.content = content
    monkeypatch.setattr(httpx, "Client", _FakeClient)


def test_restore_punctuation_accepts_pure_punct_insertion(monkeypatch):
    from agora.server.tools_bos.voice import restore_punctuation

    raw = "今天的周会决定三件事第一下周三开评审会第二周五前完成文档"
    _patch_llm(
        monkeypatch,
        "今天的周会决定三件事。第一，下周三开评审会。第二，周五前完成文档。",
    )
    text, ok = restore_punctuation(raw)
    assert ok and text.count("。") == 3


def test_restore_punctuation_rejects_rewrite(monkeypatch):
    from agora.server.tools_bos.voice import restore_punctuation

    raw = "今天的周会决定三件事第一下周三开评审会第二周五前完成文档"
    _patch_llm(monkeypatch, "周会决定了三件事：评审会与文档。")
    assert restore_punctuation(raw) == (raw, False)


def test_restore_punctuation_skips_already_punctuated(monkeypatch):
    from agora.server.tools_bos.voice import restore_punctuation

    _patch_llm(monkeypatch, "不应被调用")
    raw = "已经有标点了，这句话不需要再处理的内容。"
    assert restore_punctuation(raw) == (raw, False)


def test_owner_nickname_and_weekday_deadline():
    result = polish(
        "第一，下周三上午开评审会，小王负责准备材料；第二，周五前更新文档，由小李牵头。"
    )
    items = result["task_items"]
    assert [i["owner"] for i in items] == ["小王", "小李"]
    assert items[0]["deadline"] == "下周三"


def test_polish_spoken_todo_is_task_but_feelings_are_not():
    """口述待办(要把…发给…审核)要进任务项; 纯情绪/想法不能误判为任务。"""
    todo = polish("提醒一下，明天上午十点前要把数据安全自查报告的初稿发给张磊审核，别忘了附上等保复测结论。")
    assert todo["kind"] == "task_list" and todo["task_items"]
    assert any("明天" in t for t in todo["time_mentions"])
    feeling = polish("今天会开得有点累，连着三个会。晚上想早点休息，陪孩子读会儿书。")
    assert feeling["kind"] == "essay" and not feeling["task_items"]


def test_asr_glossary_correction_and_prompt():
    """领域词表: 确定性纠错 + initial_prompt 带领域词(实测 灯保附册→等保复测 等)。"""
    from agora.server.tools_bos.voice import _asr_prompt, apply_glossary

    fixed, n = apply_glossary("别忘了附上灯保附册结论，明天的陈报要看。")
    assert n == 2 and "等保复测" in fixed and "晨报" in fixed
    assert "等保复测" in _asr_prompt() and "晨报" in _asr_prompt()
    # 不在词表里的文本不动
    same, zero = apply_glossary("今天天气不错")
    assert same == "今天天气不错" and zero == 0
