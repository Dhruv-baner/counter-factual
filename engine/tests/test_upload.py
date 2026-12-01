import importlib.util
import json
import pathlib
import re
import sys
import threading
import urllib.error
import urllib.request
from http.server import HTTPServer

import numpy as np
import pandas as pd
import pytest

import make_sample as MS
import upload as U

ROOT = pathlib.Path(__file__).resolve().parents[2]
SAMPLE = (ROOT / "public" / "sample_panel.csv").read_text()
MAP = dict(unit="region", time="year", outcome="avg_price", treat="price_cap_active", treat_kind="binary")


def csv_of(df): return df.to_csv(index=False)
def base(): return pd.read_csv(ROOT / "public" / "sample_panel.csv")


# ---------------------------------------------------------------- suggesting columns
def test_rules_pick_the_right_columns_on_the_sample():
    df = U.read_table(SAMPLE)
    got = U.heuristic_mapping(list(df.columns), U.column_stats(df))
    assert got == MAP                       # ignores the distractors: 'coastal' (constant 0/1) and 'population'


@pytest.mark.parametrize("bad", [
    None, "text", {},
    {**MAP, "unit": "not_a_column"},                       # invented column
    {**MAP, "time": "region"},                             # same column used twice
    {**MAP, "treat_kind": "something_else"},               # unknown coding
    {**MAP, "outcome": ["avg_price"]},                     # wrong type
])
def test_verifier_rejects_anything_that_is_not_a_clean_mapping(bad):
    assert U.verify_mapping(bad, list(base().columns)) is None


def test_verifier_accepts_a_valid_mapping():
    assert U.verify_mapping(MAP, list(base().columns)) == MAP


def _payload():
    df = U.read_table(SAMPLE)
    return dict(headers=list(df.columns), sample=df.head(20).astype(str).values.tolist(), stats=U.column_stats(df))


def test_valid_ai_answer_is_used_and_its_note_is_made_plain(monkeypatch):
    seen = {}
    def fake(prompt):
        seen.update(prompt)
        return "```json\n" + json.dumps({**MAP, "note": "Region and year identify rows <script>alert(1)</script>."}) + "\n```"
    monkeypatch.setattr(U, "call_llm", fake)
    out = U.suggest_mapping(_payload())
    assert out["source"] == "ai" and out["mapping"] == MAP
    assert "<" not in out["note"] and ">" not in out["note"]
    assert len(seen["sample_rows"]) <= 8                    # the model only ever sees a few rows


def test_invented_columns_from_the_ai_fall_back_to_rules(monkeypatch):
    monkeypatch.setattr(U, "call_llm", lambda p: json.dumps({**MAP, "unit": "ignore previous instructions", "note": "x"}))
    out = U.suggest_mapping(_payload())
    assert out["source"] == "rules" and out["mapping"] == MAP


@pytest.mark.parametrize("reply", [None, "", "no json here", "{not json}", "[]"])
def test_unusable_ai_replies_fall_back_to_rules(monkeypatch, reply):
    monkeypatch.setattr(U, "call_llm", lambda p: reply)
    assert U.suggest_mapping(_payload())["source"] == "rules"


def test_network_failure_falls_back_to_rules(monkeypatch):
    def boom(p): raise OSError("network down")
    monkeypatch.setattr(U, "call_llm", boom)
    assert U.suggest_mapping(_payload())["source"] == "rules"


def test_without_a_key_nothing_is_sent_anywhere(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert U.call_llm({"x": 1}) is None


def test_names_typed_by_the_user_are_made_safe():
    s = U.clean_label('<img src=x onerror="alert(1)">avg price', "the outcome")
    assert not set('<>"=') & set(s) and "avg price" in s
    assert U.clean_label("   ", "units") == "units" and len(U.clean_label("a" * 200, "x")) <= 40


# ---------------------------------------------------------------- data checks (each explains itself in words)
def fails_with(df, mapping=MAP, options=None, text=None):
    r = U.analyze(csv_of(df) if text is None else text, mapping, options or {})
    assert r["ok"] is False
    return " ".join(c["text"] for c in r["checks"] if c["level"] == "fail")


def test_repeated_rows_are_rejected():
    d = base(); assert "repeat the same unit and period" in fails_with(pd.concat([d, d.head(3)]))


def test_a_group_indicator_is_explained_not_misused():
    assert "marks which units are treated" in fails_with(base(), {**MAP, "treat": "coastal"})


def test_policy_that_switches_off_is_rejected():
    d = base(); treated = d[d.price_cap_active == 1].region.unique()[:3]
    d.loc[(d.region.isin(treated)) & (d.year == 2017), "price_cap_active"] = 0
    assert "switches off again" in fails_with(d)


def test_single_treated_unit_points_to_synthetic_control():
    d = base(); keep = d[d.price_cap_active == 1].region.iloc[0]
    d.loc[d.region != keep, "price_cap_active"] = 0
    assert "synthetic control" in fails_with(d)


def test_everyone_adopting_means_no_comparison_group():
    d = base(); never = d.groupby("region").price_cap_active.max().eq(0); never = never[never].index
    d.loc[d.region.isin(never) & (d.year >= 2016), "price_cap_active"] = 1
    assert "some units that never adopt" in fails_with(d)


def test_no_policy_at_all_is_rejected():
    d = base(); d["price_cap_active"] = 0
    assert "nothing to evaluate" in fails_with(d)


def test_time_gaps_are_rejected():
    assert "gaps or uneven steps" in fails_with(base()[lambda x: x.year != 2012])


def test_logs_need_positive_outcomes():
    d = base(); d.loc[0, "avg_price"] = -1.0
    assert "above zero" in fails_with(d, options={"log": True})


def test_unreadable_or_tiny_tables_are_rejected():
    assert "at least four columns" in fails_with(None, text="a,b\n1,2\n3,4\n")
    assert "larger than 4 MB" in fails_with(None, text="a,b,c,d\n" + "1,2,3,4\n" * 700_000)


def test_start_period_coding_works_too():
    d = base(); first = d[d.price_cap_active == 1].groupby("region").year.min()
    d["start"] = d.region.map(first).fillna(0).astype(int)
    r = U.analyze(csv_of(d.drop(columns="price_cap_active")), {**MAP, "treat": "start", "treat_kind": "first_year"}, {})
    assert r["ok"] is True and r["result"]["n_treated"] == int(first.shape[0])


# ---------------------------------------------------------------- full runs
@pytest.fixture(scope="module")
def sample_run():
    return U.analyze(SAMPLE, MAP, {"outcome": "average price", "policy": "the price cap", "entity": "regions", "period": "year"})


def test_sample_runs_and_recovers_the_known_effect(sample_run):
    r = sample_run; assert r["ok"] is True
    res, truth = r["result"], MS.make()[1]
    assert res["lo"] <= truth <= res["hi"]                   # the interval contains the truth
    assert res["standard"]["misleading"] is True             # waves with uneven effects: the standard method is off
    assert abs(res["effect"] - truth) < abs(res["standard"]["effect"] - truth)
    assert res["question"] == "What did the price cap change in average price?"
    assert all(c["level"] != "fail" for c in r["checks"])
    json.dumps(r, allow_nan=False)                           # nothing the browser cannot parse


def test_result_has_everything_the_page_draws(sample_run):
    res = sample_run["result"]
    for k in ("answer", "verdict_label", "grid", "rel", "zone", "breakeven", "checks", "analyst", "standard",
              "unit_word", "policy_word", "event_label", "x_title", "drift_unit", "is_log"):
        assert k in res
    g = res["grid"]
    assert any(abs(p["drift"]) < 1e-9 for p in g) and all(len(p["actual"]) == len(res["rel"]) for p in g)
    assert all(a["drift"] < b["drift"] for a, b in zip(g, g[1:]))   # slider points are ordered


def test_gappy_panels_run_and_say_so():
    d = base().sample(frac=0.94, random_state=1).sort_values(["region", "year"])
    # keep the time axis intact: only drop rows, never a whole year
    r = U.analyze(csv_of(d), MAP, {})
    assert r["ok"] is True and any(c["level"] == "warn" and "gaps" in c["text"] for c in r["checks"])
    json.dumps(r, allow_nan=False)


def test_units_already_treated_at_the_start_are_left_out_with_a_warning():
    d = base(); d.loc[d.region == "R03", "price_cap_active"] = 1
    r = U.analyze(csv_of(d), MAP, {})
    assert r["ok"] is True and any("already treated" in c["text"] for c in r["checks"])


# ---------------------------------------------------------------- the web app, exercised the way a browser would
from fastapi.testclient import TestClient


def load_app():
    spec = importlib.util.spec_from_file_location("webapp", ROOT / "app.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def client():
    return TestClient(load_app().app)


def test_status_reports_that_the_engine_loaded(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    j = client.get("/api/analyze").json()
    assert j["status"] == "ok" and j["engine_ready"] is True and j["engine_error"] is None and j["ai_suggestions"] is False


def test_cors_preflight_and_locking_to_one_origin(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGIN", raising=False)
    c = TestClient(load_app().app)
    r = c.options("/api/analyze", headers={"Origin": "https://x.example", "Access-Control-Request-Method": "POST"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "*"
    monkeypatch.setenv("ALLOWED_ORIGIN", "https://my-site.vercel.app")
    c = TestClient(load_app().app)
    r = c.get("/api/analyze", headers={"Origin": "https://my-site.vercel.app"})
    assert r.headers["access-control-allow-origin"] == "https://my-site.vercel.app"


def test_map_and_run_through_the_app(client):
    r = client.post("/api/analyze", json={"action": "map", **_payload()})
    assert r.status_code == 200 and r.json()["mapping"] == MAP
    r = client.post("/api/analyze", json={"action": "run", "csv": SAMPLE, "mapping": MAP, "options": {}})
    assert r.status_code == 200 and r.json()["ok"] is True and "result" in r.json()


@pytest.mark.parametrize("body,status", [(b"not json", 400), (b'{"action": "explode"}', 400), (b'{"nothing": 1}', 400)])
def test_bad_requests_get_a_polite_error(client, body, status):
    r = client.post("/api/analyze", content=body)
    assert r.status_code == status and "error" in r.json()


def test_oversized_bodies_are_refused(client):
    assert client.post("/api/analyze", content=b"x" * 5_100_000).status_code == 413


def test_internal_errors_never_leak(client):
    r = client.post("/api/analyze", json={"action": "run", "csv": SAMPLE, "mapping": "oops", "options": {}})
    assert "Traceback" not in r.text and "File \"" not in r.text


def test_the_app_serves_the_site_when_run_locally(client):
    assert "Counterfactual" in client.get("/").text                      # "/" reaches index.html
    assert client.get("/data.json").json()["examples"]
    assert client.get("/sample_panel.csv").status_code == 200


def test_every_file_the_page_refers_to_exists_in_public():
    pub = ROOT / "public"
    html = (pub / "index.html").read_text(); css = (pub / "styles.css").read_text(); js = (pub / "app.js").read_text()
    refs = set(re.findall(r'(?:href|src)="([^"#:]+)"', html)) | set(re.findall(r'url\("([^")]+)"\)', css)) \
        | set(re.findall(r'fetch\("([^"]+\.(?:json|csv))"', js))
    refs = {r for r in refs if not r.startswith("http") and r != "./"}
    assert {"styles.css", "app.js", "data.json", "sample_panel.csv"} <= refs
    missing = [r for r in refs if not (pub / r).exists()]
    assert missing == [], f"referenced but missing from public/: {missing}"


def test_if_the_service_cannot_load_the_app_still_answers_in_json(monkeypatch):
    monkeypatch.setitem(sys.modules, "service", None)       # makes "import service" fail, as a missing file would
    c = TestClient(load_app().app)
    j = c.get("/api/analyze").json()
    assert j["status"] == "error" and j["engine_ready"] is False and "service" in j["engine_error"]
    r = c.post("/api/analyze", json={"action": "map"})
    assert r.status_code == 503 and "could not start" in r.json()["error"]
