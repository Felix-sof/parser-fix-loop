"""The steps demo/run_demo.ps1 shows, one subcommand each. Output is what the viewer sees.

    uv run python demo/steps.py canary|fix|fallback|verify|guard|evals|ledger

Each step runs the loop's own modules (loop.run_agent, loop.guard, loop.selfcheck) in the
demo workspace and prints their results. Numbers come from those runs or from files in
the repo (evals/results/*.csv, the ledger branch); none are typed in here.
"""

import csv
import json
import sys
import threading
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from break_parser import stage
from common import OUT, ROOT, git, python, say

RESULTS = ROOT / "evals" / "results"
FORMAT_CASE = "hn-points-format"


@contextmanager
def ticking(label: str):
    """Print the elapsed time every 10 s, so a long wait is visibly a running one."""
    done, started = threading.Event(), time.monotonic()

    def tick() -> None:
        while not done.wait(10):
            say(f"  ... {label}: {time.monotonic() - started:.0f} sn")

    thread = threading.Thread(target=tick, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()
        say(f"  {label}: {time.monotonic() - started:.1f} sn sürdü")


def load(name: str) -> dict:
    path = OUT / name
    if not path.exists():
        raise SystemExit(f"{name} yok: önce demo/break_parser.py ve önceki adımlar çalışmalı")
    return json.loads(path.read_text("utf-8"))


def eval_rows(variant: str) -> list[dict]:
    with (RESULTS / f"matrix-{variant}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def number(row: dict, key: str) -> float:
    return float(row.get(key) or 0)


def money(row: dict, key: str) -> str:
    return f"${number(row, key):.3f}"


def canary() -> None:
    case = load("case.json")
    proc = python("-m", "pytest", "tests/offline/test_parsers.py", "-q", "--tb=no", "--no-header")
    new_test = case["test_id"].split("::")[1]
    say(
        *(
            line
            for line in proc.stdout.splitlines()
            if line.startswith("FAILED") or "passed" in line
        )
    )
    if proc.returncode == 0 or new_test not in proc.stdout:
        raise SystemExit("beklenen kırmızı test görülmedi")
    say("", "KIRMIZI: değişen sayfa okunamıyor, eski sayfalar hâlâ okunuyor.")


def baseline() -> dict:
    proc = python(
        "-m", "loop.run_agent", "--variant", "no-model-baseline", "--out-dir", str(OUT)
    )  # fmt: skip
    if proc.returncode != 0:
        raise SystemExit(f"run_agent failed:\n{proc.stdout}{proc.stderr}")
    return load("run_result.json")


def fix() -> None:
    say("1) Modelsiz deneme: kaybolan CSS seçicisi için sayfada yeni aday aranıyor.")
    with ticking("deneme + testler"):
        result = baseline()
    git("add", "-A", "-N")
    patch = git("diff", "--binary", "HEAD")
    (OUT / "agent.patch").write_text(patch, encoding="utf-8", newline="")
    say(
        *(
            line
            for line in patch.splitlines()
            if line[:1] in "+-" and line[:3] not in ("+++", "---")
        )
    )
    say(f"SONUÇ: {result['subtype']} | model çağrısı: 0 | token: {result['tokens_in']}")
    if result["subtype"] != "success" or not patch:
        raise SystemExit("modelsiz deneme bu kez düzeltemedi")


def fallback() -> None:
    """The other branch of the cascade: the heuristic gives up. The model run is a record."""
    stage("format")
    say('2) Daha zor bir değişiklik: "546 points"  ->  "Points: 546"')
    result = baseline()
    if result["subtype"] == "success":
        raise SystemExit("the heuristic fixed the format case: the narration no longer holds")
    say(f"Modelsiz deneme: {result['subtype']} (çözemedi). Burada sıra LLM'e gelir.")
    row = next(r for r in eval_rows("cascade-gemini") if r["case"] == FORMAT_CASE)
    say(
        "KAYITLI KOŞU (şimdi çalışmıyor; evals/results/matrix-cascade-gemini.csv):",
        f"  {row['model']}: {'PASS' if row['passed'] == 'True' else 'FAIL'}, "
        f"{number(row, 'turns'):.0f} model çağrısı, {number(row, 'seconds'):.0f} sn, "
        f"eşdeğer {money(row, 'equivalent_cost_usd')}, ödenen {money(row, 'cost_usd')}",
    )


def verify() -> None:
    case, patch = load("case.json"), OUT / "agent.patch"
    git("reset", "-q", "--hard", "HEAD")
    git("clean", "-ffdxq")
    dirty = git("status", "--porcelain").strip()
    say(f"1) Çalışma kopyası sıfırlandı. Kalan değişiklik: {dirty or 'yok'}")
    guard_proc = python(
        "-m", "loop.guard", "--patch", str(patch), "--snapshot", case["fixture"],
        "--json-out", str(OUT / "guard.json"),
    )  # fmt: skip
    say(f"2) Diff guard, gerçek yama: {guard_proc.stdout.strip()}")
    git("apply", "--include=parsers/*.py", str(patch))
    say("3) Yalnızca parsers/ yaması temiz kopyaya uygulandı. Test paketi baştan çalışıyor.")
    with ticking("test paketi"):
        python("-m", "loop.selfcheck", "--out-dir", str(OUT))
    result = load("selfcheck.json")
    skipped = sum(1 for _ in ET.parse(OUT / "junit.xml").getroot().iter("skipped"))
    ran = result["tests"] - skipped
    say(
        f"4) JUnit XML: {ran} test çalıştı, {result['failures']} başarısız, "
        f"{result['errors']} hata, {skipped} atlandı",
        "   (atlananlar: gizli eval cevaplarını isteyen testler; bu kopyada cevaplar yok)",
        f"SONUÇ: {'PASS' if result['passed'] else 'FAIL'}",
    )
    if not result["passed"] or guard_proc.returncode != 0:
        raise SystemExit("; ".join(result["reasons"]) or "guard reddetti")


def guard() -> None:
    patch = Path(__file__).with_name("bad_agent.patch")
    say("Elle yazılmış kötü yama (demo/bad_agent.patch):")
    for line in patch.read_text("utf-8").splitlines():
        if line.startswith("+++ b/"):
            say(f"  {line[6:]}")
        elif line.startswith("+"):
            say(f"    {line}")
    proc = python(
        "-m", "loop.guard", "--patch", str(patch), "--snapshot", load("case.json")["fixture"]
    )  # fmt: skip
    say("", proc.stdout.strip())
    if proc.returncode == 0:
        raise SystemExit("guard kötü yamayı geçirdi: bu bir hata")


def evals() -> None:
    labels = {
        "cascade-gemini": "cascade (önce modelsiz, sonra LLM)",
        "raw-api-gemini": "yalnızca LLM",
        "no-model-baseline": "modelsiz",
    }
    committed = git("log", "-1", "--format=%cs", "--", "evals/results", cwd=ROOT).strip()
    say(f"KAYITLI KOŞU: evals/results/*.csv (son commit {committed}), her vaka bir kez", "")
    say(f"{'Yöntem':<36}{'Geçen':>7}{'Model çağrısı':>15}{'Düzeltme başına eşdeğer':>25}")
    calls = {}
    for variant, label in labels.items():
        rows = eval_rows(variant)
        passed = sum(r["passed"] == "True" for r in rows)
        # The baseline's "turns" are heuristic attempts, not model calls.
        calls[variant] = (
            0 if variant == "no-model-baseline" else sum(number(r, "turns") for r in rows)
        )
        cost = sum(number(r, "equivalent_cost_usd") for r in rows) / passed
        say(f"{label:<36}{f'{passed}/{len(rows)}':>7}{calls[variant]:>15.0f}{f'${cost:.3f}':>25}")
    saved = 1 - calls["cascade-gemini"] / calls["raw-api-gemini"]
    say("", f"Cascade, yalnızca LLM'e göre %{saved * 100:.0f} daha az model çağrısı yaptı.")


def ledger() -> None:
    text = git("show", "origin/ledger:runs/ledger.jsonl", cwd=ROOT)
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    demo = [r for r in rows if r.get("demo")]
    real = [r for r in rows if not r.get("demo")]
    broken = sum(r.get("status") == "broken" for r in real)
    unknown = sum(r.get("status") == "unknown" for r in real)
    say("Zorla bozulan demo koşuları:", "")
    say(f"{'Tarih':<12}{'Hedef':<7}{'Token':>8}{'Eşdeğer':>10}{'Ödenen':>9}  Sonuç")
    for r in demo:
        tokens = number(r, "tokens_in") + number(r, "tokens_out")
        known = r.get("tokens_in") is not None
        link = (r.get("pr_url") or r.get("issue_url") or "").split("/parser-fix-loop/")[-1]
        say(
            f"{r['ts'][:10]:<12}{r['target']:<7}{f'{tokens:.0f}' if known else '-':>8}"
            f"{money(r, 'equivalent_cost_usd') if known else '-':>10}"
            f"{money(r, 'cost_usd') if known else '-':>9}  {link}"
        )
    say(
        "",
        f"Demo dışı koşu: {len(real)} | gerçek bozulma: {broken} | "
        f"sonucu kaydedilememiş: {unknown}",
        f"Toplam ödenen: ${sum(number(r, 'cost_usd') for r in rows):.3f}",
    )


STEPS = {f.__name__: f for f in (canary, fix, fallback, verify, guard, evals, ledger)}


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in STEPS:
        say(f"kullanım: steps.py {'|'.join(STEPS)}")
        return 2
    try:
        STEPS[sys.argv[1]]()
    except SystemExit as exc:
        say(f"HATA: {exc}")
        return 1
    except Exception as exc:  # print it masked instead of a raw traceback on screen
        say(f"HATA: {type(exc).__name__}: {str(exc)[:500]}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
