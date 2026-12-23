"""Start a bonus drop from the VPS (no restart needed). Example: in 1 hour, for 3 hours, 5 cards of 88-95 OVR:

  venv/bin/python tools/bonus_spawn.py start
  venv/bin/python tools/bonus_spawn.py start --wait 60 --hours 3 --cards 5 --ovr 88-95
  venv/bin/python tools/bonus_spawn.py status
  venv/bin/python tools/bonus_spawn.py stop
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bonus_spawn as b  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))


def clock(ts):
    return datetime.fromtimestamp(ts, IST).strftime("%d %b %I:%M %p")


a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
a.add_argument("do", choices=["start", "status", "stop"])
a.add_argument("--wait", type=float, default=60, help="minutes until the window opens")
a.add_argument("--hours", type=float, default=3)
a.add_argument("--cards", type=int, default=5)
a.add_argument("--ovr", default="88-95")
o = a.parse_args()
plan = b.load()

if o.do == "stop":
    print("Bonus drop stopped." if b.stop() else "No bonus drop is running.")
elif o.do == "status":
    if not plan:
        print("No bonus drop is running.")
    else:
        print(f"{clock(plan['start'])} to {clock(plan['end'])} (IST), {plan['lo']}-{plan['hi']} OVR, "
              f"{len(plan['done'])}/{len(plan['times'])} cards out")
        for d in plan["done"]:
            print(f"  {clock(d['ts'])}  {d['card']} ({d['ovr']})  {d['server']}")
else:
    if plan and time.time() <= plan["end"]:
        sys.exit("A bonus drop is already planned. Use 'status' or 'stop' first.")
    try:
        lo, hi = sorted(int(x) for x in o.ovr.split("-")) if "-" in o.ovr else (int(o.ovr),) * 2
    except ValueError:
        sys.exit("--ovr must look like 88-95")
    if not (1 <= o.cards <= 50 and 0 < o.hours <= 72 and o.wait >= 0):
        sys.exit("Cards 1-50, hours up to 72, wait 0 or more.")
    from bonus_spawn_cog import card_pool
    n = len(card_pool(lo, hi))
    if not n:
        sys.exit(f"No card of {lo}-{hi} OVR can spawn right now.")
    plan = b.new_plan(o.wait, o.hours, o.cards, lo, hi)
    b.save(plan)
    print(f"Planned: {o.cards} cards of {lo}-{hi} OVR (from {n} cards), "
          f"between {clock(plan['start'])} and {clock(plan['end'])} IST. It ends by itself.")
