"""How a player moves in Rush Cricket 3D: the kind of run-up and action, the bowling arm, and women players.

Only the KIND of action goes to the game (long and smooth, slinging, stiff-armed ...). The face in the game is always
an invented one. A player who is not in here gets a run-up of his own from his name, so nothing breaks for new cards.

To add a bowler: put his name (small letters, no tag) into the line of the kind that fits.
Kinds, pace: smooth express bolt tower stiff sling round leap amble tall medium / spin: off off_leap off_quiet leg leg_quick leg_bound open
"""
from __future__ import annotations

import re

_KINDS = {
    "bolt": "dale steyn",
    "tower": "mitchell starc*",
    "smooth": "james anderson; pat cummins; michael holding; richard hadlee; kagiso rabada; josh hazlewood; trent boult*; zaheer khan*; "
              "imran khan; allan donald; mohammed shami; tim southee; mohammad amir*; naseem shah; jhye richardson; ellyse perry; lauren bell; matt henry; alzarri joseph; kapil dev; umesh yadav; david willey*; ben dwarshuis*; nandre burger*",
    "express": "shoaib akhtar; brett lee; shaheen afridi*; mark wood; lockie ferguson; shaun tait; waqar younis; fidel edwards; shannon gabriel; darcie brown; dushmantha chameera; wahab riaz*; umran malik",
    "stiff": "jasprit bumrah",
    "sling": "lasith malinga; mitchell johnson*; matheesha pathirana; sohail tanvir*; nuwan thushara",
    "round": "malcolm marshall; wasim akram*; mohammed siraj; mohd siraj; jerome taylor; kemar roach; hasan ali; junaid khan*; taskin ahmed; harshal patel; nathan ellis",
    "leap": "stuart broad; andrew flintoff; ishant sharma; jawagal srinath; s.sreesanth; jacques kallis; ben stokes; liam plunkett; lea tahuhu; lungi ngidi",
    "amble": "jofra archer; glenn mcgrath; bhuvneshwar kumar; shaun pollock; chaminda vaas*; renuka singh; arshdeep singh*; ashish nehra*; sam curran*; jhulan goswami; mohammad asif; reece topley*; hardik pandya",
    "tall": "curtly ambrose; joel garner; courtney walsh; marco jansen*; kyle jamieson; jason holder; steven finn; cameron green; morne morkel; mitchell marsh",
    "medium": "ian botham; garfield sobers*; dwayne bravo; shane watson; andre russell; james neesham; marcus stoinis; steve waugh; mohinder amarnath; sourav ganguly; peter siddle; wayne parnell*",
    "off": "nathon lyon; nathan lyon; ashleigh gardner; hayley matthews; charlie dean; moeen ali; harbhajan singh; washington sundar; roston chase; virender sehwag; rahkeem cornwall; michael bracewell",
    "off_leap": "ravi ashwin; saqlain mushtaq; graeme swann",
    "off_quiet": "sunil narine; maheesh theekshana; mujeeb ur rahman; varun chakravarthy; varun chakaravarthy; will jacks; glenn maxwell; glenn phillips",
    "open": "muttiah muralitharan; sikandar raza; shakib al hasan*; saeed ajmal",
    "leg": "shane warne; adam zampa; yuzvrendra chahal; amit mishra; poonam yadav; alana king; georgia wareham; adil rashid; ish sodhi; sophie molineux*; jess jonassen*; radha yadav*; daniel vettori*; pragyan ojha*; keshav maharaj*",
    "leg_quick": "rashid khan; ravi bishnoi; shadab khan; ravindra jadeja*; axar patel*; imad wasim*; krunal pandya*; akeal hosein*; samuel badree; ashton agar*; taijul islam*; shahid afridi",
    "leg_bound": "anil kumble; kuldeep yadav*; noor ahmad*; mitchell santner*; sanath jayasuriya*; yuvraj singh*; rachin ravindra*; wanindu hasaranga; liam livingstone",
}
WOMEN = {n.strip() for n in """ashleigh gardner; ellyse perry; charli knott; sophie devine; sophie molineux; georgia wareham; hayley matthews; caoimhe bray; charlie dean;
 chloe tryon; jess jonassen; nida dar; laura wolvaardt; meg lanning; mithali raj; beth mooney; madeline penna; smriti mandhana; harmanpreet kaur; danni wyatt; shafali verma;
 phoebe litchfield; tammy beaumont; sophia dunkley; tazmin brits; georgia redmayne; alyssa healy; richa ghosh; amy jones; yastika bhatia; afy fletcher; lucy hamilton; chloe ainsworth;
 rosemary mair; kate cross; lauren bell; renuka singh; alana king; radha yadav; darcie brown; lea tahuhu; poonam yadav; jhulan goswami""".split(";")}
ACT = {}
for _kind, _names in _KINDS.items():
    for _n in _names.split(";"):
        _n = _n.strip()
        ACT[_n.rstrip("*")] = (_kind, "L" if _n.endswith("*") else "R")       # * = left arm


def of(name: str, role=None) -> dict:
    """Extra fields for the game. `role` is the card's saved role (LBOWL / RBOWL tell the arm)."""
    key = re.sub(r"\s*\(.*?\)", "", str(name)).strip().lower()
    act, arm = ACT.get(key, ("", ""))
    if role in ("LBOWL", "RBOWL"):
        arm = role[0]
    out = {}
    if act:
        out["act"] = act
    if arm:
        out["arm"] = arm
    if key in WOMEN:
        out["f"] = 1
    return out
