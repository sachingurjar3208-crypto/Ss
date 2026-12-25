"""Hidden real-life powers: what each player is really known for. Never shown to players.

name | batting powers | bowling powers         (number = strength: 1 good, 2 excellent, 3 one of the best ever at it)
The name is the card name without its tag, so every version of a player - (S1), (TOTY) ... - gets the same power.
What each word does is in real_power.py.
"""
DATA = """
# ── all-rounders ──
Marco Jansen | six1 str1 | bnc2 new2 swg1
Ashleigh Gardner | six2 leg1 | turn2 wkt1
Rashid Khan | leg2 six1 | goo3 eco3
Ellyse Perry | off2 rot1 set1 | swg2 seam1
Jacques Kallis | wall3 off2 | swg1 prt2
Sikandar Raza | spin2 death2 | goo1 eco1
Ben Stokes | chase3 leg2 six1 | prt2 bnc1
Charli Knott | six2 pp1 | turn1
Richard Hadlee | six1 | seam3 swg2 new2
Sophie Devine | six3 pp2 | swg1 dth1
Sophie Molineux | pp1 off1 | new1 eco2
Kapil Dev | six2 death1 | swg3 new2
Steve Waugh | wall2 leg2 | slo2 dth2
Andrew Flintoff | six2 str1 | exp2 bnc1 yrk1
Garfield Sobers | off2 six2 | swg2 new1
Georgia Wareham | death1 leg1 | turn2 wkt1
Glenn Maxwell | beh3 spin2 | eco1
Ian Botham | six2 short2 | swg3 wkt1
Imran Khan | wall1 str1 | swg3 yrk2
Shakib Al Hasan | off1 rot1 | eco2 mid2
Shane Watson | short2 str2 pp1 | swg1 seam1
Shaun Pollock | death1 str1 | seam3 eco3
Hardik Pandya | death3 str2 | bnc2 slo1
Yuvraj Singh | six3 leg2 | prt2
Daniel Vettori | rot1 beh1 | eco3 mid2
Mohinder Amarnath | short2 pace2 | slo2
Sanath Jayasuriya | pp3 off2 | eco1
Hayley Matthews | pp2 str2 | turn2 eco1
Ravindra Jadeja | death1 rot1 | eco3 flat2
Caoimhe Bray | death1 | new2 wkt1
Yusuf Pathan | six3 spin2 | eco1
Aaron Hardie | str1 six1 | seam1 swg1
Andre Russell | six3 death3 | bnc1 dth1
Jason Holder | six1 str1 | seam2 bnc1
Sunil Narine | pp3 six1 | goo3 eco3
Donovan Ferreira | death3 six3 | eco1
Kieron Pollard | six3 death2 | slo2
Mitchell Santner | death1 str1 | eco3 mid1
Axar Patel | spin2 six1 | eco2 new2
Cameron Green | str2 six1 | bnc2 exp1
Dwayne Bravo | death1 off1 | slo3 dth3
Marcus Stoinis | death2 str2 | slo1 dth1
Shivam Dube | spin3 six3 | slo1
Michael Bracewell | chase2 leg1 | turn1 eco1
Moeen Ali | off2 six1 | turn2 mid1
Rachin Ravindra | off2 pp1 | eco1
Romario Shepherd | death3 six3 | slo1 dth1
Sam Curran | death1 leg1 | swg2 dth2
James Neesham | death2 six1 | wkt1 dth1
Liam Livingstone | six3 str1 | turn1 goo1
Shadab Khan | spin1 rot1 | goo2 mid1
Will Jacks | pp2 six2 | turn1
Charlie Dean | rot1 | turn2 mid1
Washington Sundar | rot1 wall1 | new2 eco2
Carlos Brathwaite | six3 death2 | slo1
Imad Wasim | death1 chase1 | new2 eco3
Krunal Pandya | rot1 leg1 | eco2 mid1
Rahkeem Cornwall | six3 str1 | turn2
Roston Chase | spin2 rot1 | turn2
Venkatesh Iyer | str1 six1 | slo1
Chloe Tryon | six3 death2 | eco1
Corey Anderson | six3 leg2 | slo1
Dhananjaya de Silva | off2 spin1 | turn2
Jess Jonassen | rot1 | eco2 dth1
Riyan Parag | six1 spin1 | turn1
Saim Ayub | leg3 pp2 | goo1 eco1
Thisara Perera | six3 death2 | slo1 wkt1
Andile Phehlukwayo | death2 chase1 | slo2 dth2
Colin de Grandhomme | six2 str1 | seam2 eco1
Cooper Connolly | leg1 six1 | eco1
David Willey | pp2 six1 | new3 swg2
Faheem Ashraf | death1 six1 | slo1 seam1
Jacob Bethell | off1 six1 spin1 | eco1
Justin Greaves | wall2 | seam1
Kedar Jadhav | chase2 rot1 | prt3
Nitish Kumar Reddy | six2 str1 | seam1
Ravi Bopara | rot1 chase1 | slo2 eco1
Soumya Sarkar | pp2 short1 | slo1
Ashton Agar | death1 | eco2 mid1
Dwaine Pretorius | death2 | dth2 slo1
Dwayne Smith | pp2 six2 | slo1
Elton Chigumbura | six2 death1 | slo1
Iftikhar Ahmed | six2 death1 | eco1
Keemo Paul | death1 | dth2 slo2
Luke Wright | pp2 off1 | seam1
Mohammad Nawaz | six1 spin1 | eco2 mid1
Moises Henriques | str1 rot1 | slo2
Nathan McCullum | death1 | eco2 new1
Nida Dar | rot1 | turn2 mid1
Ryan McLaren | death1 | seam1 dth1
Samit Patel | rot1 spin1 | eco2
Sohail Tanvir | death1 | new3 slo2
Tim Bresnan | death1 | swg1 dth1
Wayne Parnell | rot1 | new2 swg2
# ── batters ──
Ricky Ponting | short3 leg2 str1
Virat Kohli | chase3 off3 rot2
Harry Brook | str2 pace2 pp1
Rohit Sharma | short3 six3 set2
Suresh Raina | off3 spin2 six1
Abhishek Sharma | pp3 six3 off1 | eco1
Shubman Gill | off2 short2 str1
Joe Root | rot3 spin2 beh2 | turn1
Don Bradman | set3 wall3 short2
Mitchell Marsh | str2 short2 six2 | seam1
Sachin Tendulkar | str3 off2 beh1
Alastair Cook | wall3 short2 off1
Daryl Mitchell | str3 spin2 chase1 | slo1
Laura Wolvaardt | off3 set2 rot1
Meg Lanning | off3 chase2 set1
Sahibzada Farhan | six3 pp2 pace1
Brian Lara | off3 set3 spin2
Michael Hussey | rot3 chase2 death2
Vivian Richards | leg3 pace3 six2
Allan Border | wall3 spin2 rot1
Brendon McCullum | pp3 beh2 six2
Chris Gayle | six3 str2 set2 | eco1
Sunil Gavaskar | wall3 pace2 str2
Hashim Amla | leg2 off2 wall2
Kane Williamson | wall2 beh2 rot2
M Jayawardene | spin3 beh2 off2
Matthew Hayden | str3 spin2 pp1
Mithali Raj | wall2 off2 chase2
Rahul Dravid | wall3 off2 set1
Shivnarine Chanderpaul | wall3 leg2 rot1
Sourav Ganguly | off3 spin2 six1 | swg1
Beth Mooney | rot3 off1 wall1
David Warner | pp3 pace2 rot1
Jonty Rhodes | rot3 spin1
Madeline Penna | death2 off1
Ross Taylor | leg3 spin2
Steve Smith | leg3 wall2 rot1
Travis Head | off3 pp3 short1 | eco1
Virender Sehwag | pp3 off3 spin2
Younis Khan | spin2 set2 chase1
Kevin Pietersen | leg3 beh2 six1
Babar Azam | off3 rot2 str1
Clive Lloyd | six2 short2 str1
Faf Du Plessis | chase2 str1 wall1
Gautam Gambhir | spin3 chase2
Ian Bell | off3 beh2
Shikhar Dhawan | off3 pp1 short1
Shreyas Iyer | spin3 str2
Smriti Mandhana | off3 pp2
Stephen Fleming | off2 leg1 pp1
VVS Laxman | leg3 spin3 chase1
Eoin Morgan | beh2 six2 chase1
Harmanpreet Kaur | leg3 six2
Martin Guptill | str3 six2
Mohammad Azruddin | leg3 spin2
Tilak Varma | chase2 spin1 off1
Alex Hales | pp2 leg2
Fakhar Zaman | leg3 set2
Pathum Nissanka | off2 pp2
Aiden Markram | off2 pace1 str1 | turn1
Danni Wyatt | off2 pp2
David Miller | death3 leg2 chase2
Dewald Brevis | six3 leg2
Marlon Samuels | chase2 off1 str1
Ruturaj Gaikwad | off2 str1 spin1
Shafali Verma | pp3 six2
Suryakumar Yadav | beh3 leg2 pace2
Temba Bavuma | wall2 rot1 chase1
Jason Roy | pp2 str2
Shimron Hetmyer | six2 death2 leg1
Phoebe Litchfield | beh3 off1
Tim David | death3 six3
Usman Khawaja | wall2 leg2
Yashasvi Jaiswal | pp3 off2
Litton Das | off2 pp1
Rinku Singh | death3 chase2 six1
Ambati Rayudu | six1 off1 spin1
Lendl Simmons | chase2 six1
Rajat Patidar | spin3 six2
Rassie van der Dussen | chase2 rot2
Tammy Beaumont | beh2 off1
Upul Tharanga | off2 pp1
Zak Crawley | off3 pace1
Charith Asalanka | chase2 leg2 | eco1
Dawid Malan | set2 off1
Evin Lewis | six3 pp1
George Bailey | death1 str1 chase1
Jake Fraser-McGurk | pp3 six3
John Campbell | pp1 six1
Manish Pandey | rot2 chase1
Ollie Pope | rot2 off1
Rilee Rossouw | six2 leg2
Sai Sudharsan | off2 rot1 str1
Shaun Marsh | off2 set1
Sherfane Rutherford | death3 six2
Sophia Dunkley | pp1 leg1
Vaibhav Sooryavanshi | six3 pp3
Colin Munro | six3 pp2
Henry Nicholls | off2 beh1
Imrul Kayes | leg1 wall1
James Vince | off3
Lahiru Thirimanne | wall2 off1
Mayank Agarwal | spin2 str1
Mominul Haque | wall2 off1
Najibullah Zadran | six2 death2
Reeza Hendricks | off1 pp1
Umar Akmal | death1 spin1 six1
Abhinav Mukund | wall2
Ahmed Shehzad | pp1 off1
Bhanuka Rajapaksa | six2 leg1
Callum Ferguson | off1 rot1
Cameron White | str2 six2
Chris Lynn | six3 short2
Danushka Gunathilaka | pp1 off1
Rovman Powell | six2 death2
Sam Konstas | beh2 pace1
Tazmin Brits | str2 pp1
Prithvi Shaw | pp3 off2
# ── keepers ──
Ab De Villiers | beh3 death3 pace2
Ms Dhoni | death3 chase3 str2
Sanju Samson | str2 six2 off1
Ishan Kishan | pp3 leg2 short1
Adam Gilchrist | pp3 off2 six1
Kumar Sangakkara | off3 spin2 rot1
Jos Buttler | beh3 death2 six2
Quinton De Kock | leg3 pp2
Andy Flower | spin3 beh2 wall2
Georgia Redmayne | set2 rot1
Alyssa Healy | pp3 off2
Rishabh Pant | leg3 beh2 spin1
Kl Rahul | off2 wall1 leg1
Shai Hope | wall2 chase2 str1
Heinrich Klaasen | spin3 six3
Jonny Bairstow | str3 pp2
Alex Carey | beh2 spin1
Brendan Taylor | beh2 set1
Mohammad Rizwan | leg2 rot2 wall1
Phil Salt | pp3 six2
Richa Ghosh | death3 six3
Ben Duckett | beh3 spin2
Glenn Phillips | six2 death2 beh1 | turn1
Josh Inglis | beh2 spin2
Nicholas Pooran | six3 spin3
Ryan Rickelton | leg2 pp2
Kusal Mendis | short2 off1
Rahmanullah Gurbaz | pp2 six2
Amy Jones | str1 off1
Dinesh Chandimal | wall1 rot1
Kusal Perera | pp2 chase2
Tim Seifert | leg2 pp2
Denesh Ramdin | rot1 death1
Matthew Wade | beh2 death2
Niroshan Dickwella | beh2 pp1
Parthiv Patel | off2 pp1
Wriddhiman Saha | off1 rot1
Craig Kieswetter | pp2 str2
Lorcan Tucker | beh1 rot1
Yastika Bhatia | leg1 rot1
# ── bowlers ──
Dale Steyn | - | swg3 exp3 wkt2
Jasprit Bumrah | - | yrk3 dth3 eco2
Mitchell Starc | - | yrk3 new3 swg2
Brett Lee | six1 | exp3 yrk2 wkt1
Arshdeep Singh | - | dth3 new2 yrk2
Malcolm Marshall | - | bnc3 swg2 wkt2
Muttiah Muralitharan | - | turn3 goo3 eco2
Shane Warne | - | turn3 flat2 prt2
Varun Chakaravarthy | - | goo3 mid2
Varun Chakravarthy | - | goo3 mid2
Curtly Ambrose | - | seam3 bnc2 eco2
Michael Holding | - | exp3 yrk2 wkt1
Afy Fletcher | - | turn2 eco1
James Anderson | - | swg3 new2 eco1
Lasith Malinga | - | yrk3 dth3 slo2
Mohammed Siraj | - | seam2 new2 swg1
Mohd Siraj | - | seam2 new2 swg1
Pat Cummins | death1 | seam3 bnc2 prt1
Shoaib Akhtar | - | exp3 yrk2 bnc2
Waqar Younis | - | yrk3 swg3
Anil Kumble | - | flat3 goo2 eco1
Courtney Walsh | - | bnc2 seam2 eco1
Tim Southee | six1 | swg3 new2
Trent Boult | - | swg3 new3
Zaheer Khan | - | swg2 slo2 new2
Chaminda Vaas | - | new3 swg3 eco1
Josh Hazlewood | - | seam3 eco3
Jofra Archer | - | exp3 bnc2 new1
Kagiso Rabada | - | exp2 wkt2 yrk1
Lucy Hamilton | - | swg2 new2
Nathon Lyon | - | turn3 prt1
Mohammed Shami | - | seam3 swg2 wkt1
Chloe Ainsworth | - | new3 swg2 yrk1
Rosemary Mair | - | swg2 slo1
Bhuvneshwar Kumar | - | swg3 new3
Alzarri Joseph | - | exp2 bnc2
Kate Cross | - | seam2 new1
Kyle Jamieson | - | bnc2 swg2
Mujeeb Ur Rahman | - | new3 goo2
Jayden Seales | - | swg2 exp1
Kemar Roach | - | swg2 seam1
Lauren Bell | - | swg3 slo1
Nathan Ellis | - | slo3 dth3
Akeal Hosein | - | new3 eco1
Amit Mishra | - | goo3 turn2
Maheesh Theekshana | - | goo3 new2
Peter Siddle | - | seam2 eco1
Renuka Singh | - | swg3 new2
Hasan Ali | - | mid2 slo2
Ish Sodhi | - | goo2 turn2
Jacob Duffy | - | swg2 new2
Liam Plunkett | - | mid3 seam1
Nuwan Kulasekara | - | swg2 new2
Steven Finn | - | exp2 bnc1
Taskin Ahmed | - | exp2 seam1
Alana King | six1 | turn3 wkt1
Chris Jordan | - | yrk2 dth2
Dushmantha Chameera | - | exp2 bnc1
Jerome Taylor | - | exp2 yrk1
Kane Richardson | - | dth2 slo2
Radha Yadav | - | eco1 mid1
Samuel Badree | - | new3 eco2
Wahab Riaz | - | exp2 bnc2 dth1
Ben Hilfenhaus | - | swg3
Darcie Brown | - | exp3
Fidel Edwards | - | exp2 yrk1
Jaydev Unadkat | - | slo3
Jhye Richardson | - | exp2 swg1
Junaid Khan | - | swg2 new1
Kyle Abbott | - | swg2 yrk1
Kyle Mills | - | new2 eco1
Lea Tahuhu | - | exp2 new1
Mitchell McClenaghan | - | wkt2 new1
Munaf Patel | - | seam2 eco1
Nathan Coulter-Nile | - | exp1 new1 swg1
Poonam Yadav | - | goo2 turn2
Pragyan Ojha | - | turn2 eco1
Reece Topley | - | new2 bnc1
Robin Peterson | - | eco1 mid1
Rubel Hossain | - | yrk2 exp1
Shannon Gabriel | - | exp2 bnc1
Sulieman Benn | - | eco1 turn1
Suranga Lakmal | - | swg2 new1
Taijul Islam | - | turn2 eco1
Wasim Akram | six1 death1 | swg3 yrk3 new2
Mitchell Johnson | - | bnc3 exp3
Ashish Nehra | - | dth2 yrk2 swg1
Mohammad Amir | - | swg3 new3
Shaheen Afridi | six1 | new3 yrk2 swg2
Kuldeep Yadav | - | turn3 goo2 mid2
Noor Ahmad | - | goo2 mid2
Ben Dwarshuis | leg1 | dth2 new1 slo1
Nandre Burger | - | exp2 swg1
Glenn McGrath | - | seam3 eco3 new2
Allan Donald | - | exp3 wkt2 swg1
Joel Garner | - | yrk3 eco3
Jhulan Goswami | - | seam2 new2 eco1
Stuart Broad | - | seam3 new2 wkt1
Harbhajan Singh | six1 | goo2 turn2 eco1
Ravi Ashwin | rot1 | goo3 turn2 new2
Ishant Sharma | - | seam2 bnc1
Jawagal Srinath | - | exp2 swg2
S.Sreesanth | - | swg3 new1
Adam Zampa | - | mid3 flat2
Adil Rashid | - | goo3 mid2
Yuzvrendra Chahal | - | mid2 wkt2 turn1
Lockie Ferguson | - | exp3 mid2
Mark Wood | - | exp3 bnc2
Matt Henry | - | seam2 new2 swg1
Harshal Patel | - | slo3 dth3
Lungi Ngidi | - | slo3 dth1
Naseem Shah | - | exp2 swg2
Umesh Yadav | - | exp2 swg1
Ravi Bishnoi | - | goo3 mid1
Kartik Tyagi | - | exp2 yrk1
Ravi Rampaul | - | wkt1 swg1
"""
