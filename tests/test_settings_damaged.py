"""Stored settings that cannot be used are left at their defaults; HomePower still loads (#647)."""
import pytest

from core import settings as S


def test_one_damaged_setting_is_left_at_its_default_and_the_rest_kept():
    cfg = {**S.DEFAULTS, "offline_after_min": "x", "import_limit_w": 4000, "daily_summary_time": "25:00", "event_charge_pct": float("inf")}
    with pytest.raises(Exception):
        S._build(cfg)
    assert S.damaged(cfg) == ["daily_summary_time", "event_charge_pct", "offline_after_min"]
    s = S.build(cfg)
    assert s.engine.import_limit_w == 4000
    assert s.offline_after_min == S.DEFAULTS["offline_after_min"]
    assert S.damaged(S.DEFAULTS) == [] and S.damaged({"not_a_setting": "x"}) == []


def test_settings_damaged_only_together_fall_back_to_the_defaults(monkeypatch):
    real = S._build

    def picky(cfg):
        if cfg.get("import_limit_w") == 4000 and cfg.get("export_limit_w") == 3000:
            raise ValueError("these two together")
        return real(cfg)
    monkeypatch.setattr(S, "_build", picky)
    s = S.build({"import_limit_w": 4000, "export_limit_w": 3000})
    assert s.engine.import_limit_w == S.DEFAULTS["import_limit_w"] and s.engine.export_limit_w is None     # the defaults: it still loads
