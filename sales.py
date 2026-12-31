"""One switch for real-money sales.

OPEN = True   RCP or cards are sold for real money; rcbet takes only free cards (bet.py says why).
OPEN = False  nothing is for sale (rcprem was removed), and rcbet takes EVERY card a player owns.
The two belong together: cards that can be bought must never be a stake. Setting this to False does not close
the Razorpay payment page or refund anybody; do that in the Razorpay dashboard.
"""
OPEN = False
