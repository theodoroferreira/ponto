from ponto.context import SessionContext
from ponto.transcribe import Utterance


def _u(speaker, text, t=0.0):
    return Utterance(speaker, text, t, t + 1)


def test_render_labels_and_order():
    ctx = SessionContext()
    ctx.add_utterance(_u("interviewer", "Reverse a list."))
    ctx.add_utterance(_u("you", "Two pointers?"))
    ctx.add_answer("auto", "Yes, swap ends.")
    assert ctx.render() == "Interviewer: Reverse a list.\nYou: Two pointers?\nAssistant: Yes, swap ends."


def test_empty_render():
    assert SessionContext().render() == ""


def _filled(n):
    ctx = SessionContext()
    for i in range(n):
        ctx.add_utterance(_u("interviewer", f"q{i}"))
    return ctx


def test_compact_keeps_last_and_screenshot():
    ctx = _filled(30)
    ctx.set_screenshot(b"PNG")
    ctx.compact("S", keep_last=20)
    lines = ctx.render().split("\n")
    assert lines[0] == "Summary of earlier conversation:"
    assert lines[1] == "S"
    items = [line for line in lines if line.startswith("Interviewer:")]
    assert len(items) == 20 and items[0] == "Interviewer: q10"
    assert ctx.screenshot == b"PNG"


def test_old_text_excludes_kept_items():
    ctx = _filled(25)
    old = ctx.old_text(keep_last=20)
    assert "q4" in old and "q5" not in old


def test_compact_twice_folds_previous_summary():
    ctx = _filled(30)
    ctx.compact("FIRST", keep_last=20)
    for i in range(30, 40):
        ctx.add_utterance(_u("interviewer", f"q{i}"))
    assert "FIRST" in ctx.old_text(keep_last=20)
    ctx.compact("SECOND", keep_last=20)
    assert "FIRST" not in ctx.render() and "SECOND" in ctx.render()


def test_needs_compaction_threshold():
    ctx = SessionContext()
    ctx.add_utterance(_u("interviewer", "x" * 400))
    assert ctx.estimated_tokens() == len(ctx.render()) // 4
    assert ctx.needs_compaction(50)
    assert not ctx.needs_compaction(10_000)


def test_compact_with_fewer_items_than_keep_is_noop():
    ctx = _filled(5)
    before = ctx.render()
    assert ctx.old_text(keep_last=20) == ""
    ctx.compact("S", keep_last=20)
    assert ctx.render() == before


def test_reset_clears_everything():
    ctx = _filled(30)
    ctx.set_screenshot(b"PNG")
    ctx.compact("S")
    ctx.reset()
    assert ctx.render() == "" and ctx.screenshot is None


def test_remove_utterance_drops_last_matching_line():
    ctx = SessionContext()
    u = _u("you", "same")
    ctx.add_utterance(u)
    ctx.add_utterance(_u("interviewer", "q"))
    assert ctx.remove_utterance(u) is True
    assert ctx.render() == "Interviewer: q"
    assert ctx.remove_utterance(u) is False
