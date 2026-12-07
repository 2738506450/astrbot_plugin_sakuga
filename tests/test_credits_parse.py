"""credits 模块的纯解析逻辑测试（不需要 AstrBot，也不需要浏览器）。

运行：python -m pytest tests -q
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import credits  # noqa: E402


def test_role_zh_maps_chief_animation_director():
    # 推文里的 CAD 是总作监，不是角色设计
    assert credits._zh_role("CAD") == "总作监"
    assert credits._zh_role("Ass. CAD") == "总作监补佐"
    assert credits._zh_role("AD") == "作监"
    assert credits._zh_role("2nd KA") == "二原"
    assert credits._zh_role("ED") == "演出"


def test_role_zh_uses_word_boundaries():
    # "Kanji Ogura" 这类人名不能被当成 KA（原画）：未知角色原样返回
    assert credits._zh_role("Kanji") == "Kanji"
    assert credits._zh_role("Key Animation (eps 1-3)") == "原画"


def test_parse_credit_lines_handles_colon_and_space_labels():
    lines = [
        "SB/ED: Shingo Yamashita",
        "CAD Robert Satou",
        "AD Seiichi Akitake",
        "KA Ukata, Aoi Kakinuma",
    ]
    title, pairs, leftover = credits.parse_credit_lines("\n".join(lines))
    labels = [label for label, _ in pairs]
    assert "SB/ED" in labels
    assert "CAD" in labels
    names = [name for _, group in pairs for name in group]
    assert "Robert Satou" in names
    assert "Seiichi Akitake" in names


def test_looks_like_staff_requires_enough_roles():
    assert credits._looks_like_staff("CAD Robert Satou\nAD Seiichi Akitake") is True
    assert credits._looks_like_staff("今天天气不错\n去吃饭") is False


if __name__ == "__main__":  # 没装 pytest 也能直接跑：python tests/test_credits_parse.py
    import traceback

    passed = 0
    for _name, _fn in sorted(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            try:
                _fn()
            except Exception:  # noqa: BLE001
                print("FAIL", _name)
                traceback.print_exc()
            else:
                passed += 1
                print("PASS", _name)
    print(f"{passed} passed")
