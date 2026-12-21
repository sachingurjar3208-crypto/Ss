"""Give every 96+ OVR card two playstyles that match the real player's style.

  venv/bin/python tools/bulk_playstyles.py            # dry run: shows what would change
  venv/bin/python tools/bulk_playstyles.py --apply    # backs up, then applies
  venv/bin/python tools/bulk_playstyles.py --undo     # puts back the backup

96-102 OVR: one playstyle, 103-105 OVR: two. Level: every card gets Gold (level 2). A slot that already has a
playstyle (e.g. Genius, CheatCode) is kept as it is; only empty slots are filled.
"""
import json
import os
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import card_db  # noqa: E402
import logic    # noqa: E402

BACKUP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "playstyles_backup_96plus.json")

PLAN = {
    "Dale Steyn (S)": ("Lethal Pace", "Swing King"),
    "Jasprit Bumrah (UTOTY)": ("Yorker King", "Death Bowler"),
    "Mitchell Starc (S)": ("Genius", "Yorker King"),
    "Ricky Ponting (S)": ("Aggressive", "Centurion"),
    "Virat Kohli (UTOTY)": ("Chase Master", "Centurion"),
    "Harry Brook (UTOTY)": ("Aggressive", "Mr360"),
    "Ab De Villiers (S)": ("CheatCode", "Mr360"),
    "Brett Lee (S)": ("Genius", "Lethal Pace"),
    "Marco Jansen (UTOTY)": ("Bouncer Specialist", "Maestro"),
    "Rohit Sharma (S3)": ("Opener", "Power Hitter"),
    "Suresh Raina (S)": ("CheatCode", "Aggressive"),
    "Harry Brook (TOTY)": ("Aggressive", "Accumulator"),
    "Abhishek Sharma (TOTY)": ("Opener", "Blitz"),
    "Jasprit Bumrah (TOTY)": ("Yorker King", "Death Bowler"),
    "Ricky Ponting (WW)": ("Anchor", "Centurion"),
    "Shubman Gill (TOTY)": ("Opener", "Accumulator"),
    "Joe Root (TOTY)": ("Anchor", "Accumulator"),
    "Marco Jansen (TOTY)": ("Bouncer Specialist", "Maestro"),
    "Ms Dhoni (EOAE)": ("Finisher", "Clutch"),
    "Sanju Samson (TOTY)": ("Aggressive", "Power Hitter"),
    "Virat Kohli (TOTY)": ("Chase Master", "Clinical"),
    "ishan kishan (TOTY)": ("Opener", "Blitz"),
    "Arshdeep Singh (TOTY)": ("Death Bowler", "Swing Master"),
    "Ashleigh Gardner (WBBL26)": ("Maestro", "Power Hitter"),
    "Don Bradman": ("Centurion", "Anchor"),
    "Mitchell Marsh (TOTY)": ("Power Hitter", "Aggressive"),
    "Rashid Khan (TOTY)": ("Spin Wizard", "Mystery"),
    "Sachin Tendulkar": ("Centurion", "Opener"),
    "ALASTAIR COOK (S2)": ("Anchor", "Accumulator"),
    "Adam Gilchrist (WW)": ("Opener", "Aggressive"),
    "Daryl Mitchell (TOTY)": ("Accumulator", "Finisher"),
    "Ellyse Perry (WBBL26)": ("Maestro", "Anchor"),
    "Glenn McGrath": ("Economical", "Wicket Hunter"),
    "Jacques Kallis": ("Maestro", "Anchor"),
    "Laura Wolvaardt (WBBL26)": ("Cover Drive Specialist", "Anchor"),
    "Malcolm Marshall": ("Lethal Pace", "Bouncer Specialist"),
    "Meg Lanning (WW)": ("Chase Master", "Centurion"),
    "Muttiah muralitharan": ("Spin Wizard", "Mystery"),
    "Sahibzada Farhan (TOTY)": ("Opener", "Aggressive"),
    "Shane warne": ("Googly Master", "Mind Games"),
    "Sikandar Raza (TOTY)": ("Maestro", "Finisher"),
    "Varun Chakaravarthy (TOTY)": ("Mystery", "Googly Master"),
    "Virat Kohli (S1)": ("Chase Master", "Cover Drive Specialist"),
    "Wasim Akram": ("Swing King", "Yorker King"),
    "Ben Stokes (RS)": ("Match Winner", "Clutch"),
    "Brian Lara (HW)": ("Centurion", "Aggressive"),
    "Charli Knott (WBBL26)": ("Maestro", "Power Hitter"),
    "Curtly Ambrose": ("Economical", "Bouncer Specialist"),
    "Marco Jansen (POTM)": ("Bouncer Specialist", "Maestro"),
    "Michael Holding": ("Lethal Pace", "Early Breaker"),
    "Michael Hussey (S2)": ("Finisher", "Clinical"),
    "Mitchell Starc (RS)": ("Yorker King", "Early Breaker"),
    "Richard Hadlee": ("Swing Master", "Maestro"),
    "Ricky Ponting": ("Aggressive", "Centurion"),
    "Sophie Devine (WBBL26)": ("Power Hitter", "Opener"),
    "Sophie Molineux (WW)": ("Spin Wizard", "Economical"),
    "Virat Kohli": ("Chase Master", "Centurion"),
    "Vivian Richards": ("Aggressive", "Power Hitter"),
    "AB De Villiers": ("Mr360", "Finisher"),
    "Adam Gilchrist": ("Opener", "Aggressive"),
    "Afy Fletcher (WW)": ("Googly Master", "Wicket Hunter"),
    "Allan Border": ("Anchor", "Clutch"),
    "Allan Donald (S1)": ("Lethal Pace", "Bouncer Specialist"),
    "Brendon Mccullum (WW)": ("Blitz", "Aggressive"),
    "Brett Lee": ("Lethal Pace", "Bouncer Specialist"),
    "Chris Gayle (HW)": ("Power Hitter", "Opener"),
    "Dale Steyn": ("Lethal Pace", "Swing King"),
    "Ellyse Perry (WW)": ("Maestro", "Anchor"),
    "James Anderson": ("Swing King", "Economical"),
    "Joel Garner": ("Yorker King", "Economical"),
    "Kapil Dev (S2)": ("Swing Master", "Maestro"),
    "Kumar sangakkara": ("Cover Drive Specialist", "Anchor"),
    "Lasith Malinga": ("Yorker King", "Death Bowler"),
    "Lasith Malinga (HW)": ("Yorker King", "Death Bowler"),
    "Mitchell Starc": ("Yorker King", "Swing Master"),
    "Mohammed Siraj (WW)": ("Early Breaker", "Swing Master"),
    "Ms Dhoni": ("Finisher", "Clutch"),
    "Pat Cummins (RS)": ("Bouncer Specialist", "Economical"),
    "Rohit Sharma": ("Opener", "Power Hitter"),
    "Rohit Sharma (RS)": ("Opener", "Blitz"),
    "Shoaib Akhtar (S2)": ("Lethal Pace", "Bouncer Specialist"),
    "Steve Waugh (S1)": ("Anchor", "Clutch"),
    "Sunil Gavaskar": ("Anchor", "Opener"),
    "Waqar Younis (S1)": ("Yorker King", "Swing King"),
}


def main():
    bad = sorted({p for pair in PLAN.values() for p in pair if p not in logic.ATTR_EFFECTS})
    if bad:
        sys.exit(f"Unknown playstyle names: {bad}")
    con = sqlite3.connect(card_db.DB_PATH)
    con.row_factory = sqlite3.Row
    if "--undo" in sys.argv:
        if not os.path.exists(BACKUP):
            sys.exit("No backup found.")
        old = json.load(open(BACKUP))
        for key, (p1, p2, l1, l2) in old.items():
            con.execute("UPDATE cards SET playstyle1=?, playstyle2=?, playstyle1_level=?, playstyle2_level=?, "
                        "updated_at=? WHERE playername_key=?", (p1, p2, l1, l2, time.time(), key))
        con.commit()
        print(f"Restored {len(old)} cards from the backup. Restart the bot.")
        return
    apply = "--apply" in sys.argv
    backup, changed, missing = {}, 0, []
    for name, (s1, s2) in PLAN.items():
        row = con.execute("SELECT * FROM cards WHERE playername_key = ?", (name.strip().lower(),)).fetchone()
        if row is None:
            missing.append(name)
            continue
        level = 2                                   # Gold for every card
        new1 = row["playstyle1"] or s1
        two = row["ovr"] >= 103                     # 103-105: two playstyles, 96-102: only one
        new2 = row["playstyle2"] or (s2 if two and s2 != new1 else None)
        l1 = row["playstyle1_level"] if row["playstyle1"] else level
        l2 = row["playstyle2_level"] if row["playstyle2"] else (level if new2 else None)
        print(f"{row['playername']:28} {row['ovr']:>3}  {new1} + {new2}  ({'Gold' if level == 2 else 'Silver'})")
        backup[row["playername_key"]] = (row["playstyle1"], row["playstyle2"], row["playstyle1_level"], row["playstyle2_level"])
        if apply:
            con.execute("UPDATE cards SET playstyle1=?, playstyle2=?, playstyle1_level=?, playstyle2_level=?, "
                        "updated_at=? WHERE playername_key=?", (new1, new2, l1, l2, time.time(), row["playername_key"]))
        changed += 1
    if missing:
        print("\nNot found:", ", ".join(missing))
    if apply:
        json.dump(backup, open(BACKUP, "w"), indent=1)
        con.commit()
        print(f"\nDone: {changed} cards. Backup: {BACKUP}. Restart the bot (systemctl restart ssbot).")
    else:
        print(f"\nDry run: {changed} cards would change. Run again with --apply.")


if __name__ == "__main__":
    main()
